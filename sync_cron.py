"""
sync_cron.py — Auto-Sync Headless 24/7 (Spotify Recently Played -> Supabase)

Diseñado para ejecutarse desde GitHub Actions cada 1 hora sin dependencias pesadas
(sin streamlit ni pandas). Replica de forma exacta la normalización de timestamps,
corte de año en hora de Chile (America/Santiago) y deduplicación atómica por
(track_uri, ts) de spotify_exporter.py.
"""

import json
import os
import sys
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

from dotenv import load_dotenv
import spotipy
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth
from sqlalchemy import create_engine, text

load_dotenv()

SPOTIFY_SCOPE = (
    "playlist-modify-public playlist-modify-private playlist-read-private "
    "user-read-recently-played user-read-currently-playing user-library-read"
)


def get_chile_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("America/Santiago")
        except Exception:
            pass
    return timezone.utc


def normalize_ts_utc(raw_ts):
    """
    Convierte cualquier timestamp ISO o objeto datetime al formato canónico exacto
    usado en spotify_history: 'YYYY-MM-DD HH:MM:SS+00:00' (UTC).
    """
    if isinstance(raw_ts, datetime):
        dt = raw_ts
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S+00:00")

    s = str(raw_ts).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    elif s.endswith("+00"):
        s = s + ":00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S+00:00")


def parse_played_at(played_at_iso):
    """
    Devuelve (ts_utc_str, local_year) a partir de item['played_at'] de Spotify.
    - ts_utc_str: 'YYYY-MM-DD HH:MM:SS+00:00' (idéntico a spotify_exporter.py)
    - local_year: año en zona horaria America/Santiago (corte 1 de enero 00:00 local)
    """
    s = str(played_at_iso).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt_utc = datetime.fromisoformat(s)
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)

    ts_str = dt_utc.strftime("%Y-%m-%d %H:%M:%S+00:00")
    local_year = dt_utc.astimezone(get_chile_tz()).year
    return ts_str, local_year


def build_db_engine(supabase_url):
    url = supabase_url.strip()
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    return create_engine(url, pool_pre_ping=True)


def load_db_token(engine):
    """Lee el token persistido en app_settings (si existe) sin alterar el esquema."""
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT value FROM app_settings WHERE key = 'spotify_token'")
            ).fetchone()
            if row and row[0]:
                data = json.loads(row[0])
                if isinstance(data, dict):
                    return data
    except Exception as exc:
        print(f"[AVISO] No se pudo leer token previo en app_settings: {exc}")
    return None


def save_db_token(engine, token_dict):
    """Actualiza el token renovado en app_settings manteniendo compatibilidad con Streamlit."""
    if not token_dict or not isinstance(token_dict, dict):
        return
    try:
        val = json.dumps(token_dict)
        with engine.begin() as conn:
            conn.execute(
                text("CREATE TABLE IF NOT EXISTS app_settings (key VARCHAR PRIMARY KEY, value TEXT);")
            )
            conn.execute(
                text(
                    """
                    INSERT INTO app_settings (key, value)
                    VALUES ('spotify_token', :v)
                    ON CONFLICT (key) DO UPDATE SET value = :v
                    """
                ),
                {"v": val},
            )
    except Exception as exc:
        print(f"[AVISO] No se pudo persistir el token renovado en app_settings: {exc}")


def resolve_fresh_token(auth_manager, env_refresh_token, engine):
    """
    Obtiene un access_token fresco sin abrir navegador ni usar .spotify_cache.
    Prioriza el refresh_token más reciente en app_settings si existe y funciona,
    con fallback inmediato a SPOTIFY_REFRESH_TOKEN del entorno.
    """
    db_token = load_db_token(engine)
    db_refresh = (db_token or {}).get("refresh_token")

    candidates = []
    if db_refresh:
        candidates.append(("app_settings", db_refresh))
    if env_refresh_token and env_refresh_token != db_refresh:
        candidates.append(("SPOTIFY_REFRESH_TOKEN", env_refresh_token))

    last_err = None
    for source_label, ref_tok in candidates:
        try:
            refreshed = auth_manager.refresh_access_token(ref_tok)
            if refreshed and refreshed.get("access_token"):
                if not refreshed.get("refresh_token"):
                    refreshed["refresh_token"] = ref_tok
                save_db_token(engine, refreshed)
                print(f"[AUTH] Token de Spotify renovado correctamente (origen: {source_label}).")
                return refreshed
        except Exception as exc:
            last_err = exc
            print(f"[AVISO] Falló renovación con {source_label}: {exc}")

    raise RuntimeError(f"No fue posible renovar el token de Spotify: {last_err}")


def sync_recent_tracks(access_token, engine):
    """
    Consulta los últimos 50 temas reproducidos en Spotify e inserta solo los nuevos
    en spotify_history con consulta batch única y deduplicación por (track_uri, ts).
    """
    sp = spotipy.Spotify(auth=access_token)
    recent = sp.current_user_recently_played(limit=50)
    items = recent.get("items", []) if isinstance(recent, dict) else []

    if not items:
        return 0, 0

    parsed_items = []
    min_ts = None

    for item in items:
        played_at_iso = item.get("played_at")
        track = item.get("track") or {}
        if not played_at_iso or not track.get("uri"):
            continue

        ts_str, local_year = parse_played_at(played_at_iso)
        if min_ts is None or ts_str < min_ts:
            min_ts = ts_str

        duration_ms = track.get("duration_ms") or 0
        artists = track.get("artists") or []
        artist_name = artists[0].get("name", "Desconocido") if artists else "Desconocido"
        album_name = (track.get("album") or {}).get("name", "")

        parsed_items.append(
            {
                "ts": ts_str,
                "year": local_year,
                "ms_played": duration_ms,
                "minutes_played": duration_ms / 60000.0,
                "hours_played": duration_ms / 3600000.0,
                "track_name": track.get("name", "Desconocido"),
                "artist_name": artist_name,
                "album_name": album_name,
                "track_uri": track["uri"],
            }
        )

    if not parsed_items or min_ts is None:
        return len(items), 0

    new_tracks_count = 0
    with engine.begin() as conn:
        existing_rows = conn.execute(
            text("SELECT track_uri, ts FROM spotify_history WHERE ts >= :min_ts"),
            {"min_ts": min_ts},
        ).fetchall()

        existing_set = set()
        for r_uri, r_ts in existing_rows:
            if r_uri and r_ts:
                existing_set.add((r_uri, normalize_ts_utc(r_ts)))

        for entry in parsed_items:
            key = (entry["track_uri"], entry["ts"])
            if key not in existing_set:
                conn.execute(
                    text(
                        """
                        INSERT INTO spotify_history
                        (ts, year, ms_played, minutes_played, hours_played, track_name, artist_name, album_name, track_uri)
                        VALUES (:ts, :year, :ms_played, :minutes_played, :hours_played, :track_name, :artist_name, :album_name, :track_uri)
                        """
                    ),
                    entry,
                )
                existing_set.add(key)
                new_tracks_count += 1

    return len(items), new_tracks_count


def main():
    now_utc = datetime.now(timezone.utc)
    now_cl = now_utc.astimezone(get_chile_tz())
    print(
        f"=== Spotify Auto-Sync | {now_cl.strftime('%Y-%m-%d %H:%M:%S %Z')} "
        f"({now_utc.strftime('%Y-%m-%d %H:%M:%S UTC')}) ==="
    )

    required_vars = [
        "SPOTIPY_CLIENT_ID",
        "SPOTIPY_CLIENT_SECRET",
        "SPOTIPY_REDIRECT_URI",
        "SPOTIFY_REFRESH_TOKEN",
        "SUPABASE_URL",
    ]
    missing = [v for v in required_vars if not os.environ.get(v, "").strip()]
    if missing:
        print(f"[ERROR] Faltan variables de entorno requeridas: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    try:
        engine = build_db_engine(os.environ["SUPABASE_URL"])
        auth_manager = SpotifyOAuth(
            client_id=os.environ["SPOTIPY_CLIENT_ID"].strip(),
            client_secret=os.environ["SPOTIPY_CLIENT_SECRET"].strip(),
            redirect_uri=os.environ["SPOTIPY_REDIRECT_URI"].strip(),
            scope=SPOTIFY_SCOPE,
            open_browser=False,
            cache_handler=MemoryCacheHandler(),
        )

        token_info = resolve_fresh_token(
            auth_manager=auth_manager,
            env_refresh_token=os.environ["SPOTIFY_REFRESH_TOKEN"].strip(),
            engine=engine,
        )

        fetched_count, inserted_count = sync_recent_tracks(
            access_token=token_info["access_token"],
            engine=engine,
        )
        skipped_count = max(0, fetched_count - inserted_count)
        print(
            f"[OK] Spotify devolvió {fetched_count} reproducciones recientes | "
            f"Insertadas en Supabase: {inserted_count} | Ya existentes (omitidas): {skipped_count}"
        )
        sys.exit(0)
    except Exception as exc:
        print(f"[ERROR] Falló la sincronización automática: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

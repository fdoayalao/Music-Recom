"""
api/index.py — Backend FastAPI listo para Vercel Serverless Functions (Fluid Compute).

Reutiliza al 100% la lógica musical de recommender.py, los escudos/exportación de
spotify_exporter.py y la sincronización headless libre de pandas de sync_cron.py.
Sin dependencias de pandas ni streamlit.
"""

import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

# Asegurar acceso a los módulos de la raíz del proyecto (tanto en local como en Vercel)
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth
from sqlalchemy import text

from recommender import (
    critic_rerank_recommendations,
    get_artist_variations,
    get_recommendations,
    get_reconnection_fallback_recommendations,
    normalize_name,
)
from spotify_exporter import (
    create_spotify_playlist,
    filter_unsaved_tracks,
    get_currently_playing,
)
from sync_cron import (
    SPOTIFY_SCOPE,
    build_db_engine,
    get_chile_tz,
    load_db_token,
    normalize_ts_utc,
    resolve_fresh_token,
    sync_recent_tracks,
)

load_dotenv()

app = FastAPI(
    title="Music Recommender API",
    version="2.0.0",
    description="Backend FastAPI libre de pandas/streamlit para Vercel + Supabase.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Engine SQLAlchemy reutilizable entre invocaciones calientes (Fluid Compute)
_DB_ENGINE = None


def get_db_engine():
    global _DB_ENGINE
    if _DB_ENGINE is not None:
        return _DB_ENGINE
    supabase_url = os.environ.get("SUPABASE_URL", "").strip()
    if not supabase_url:
        raise HTTPException(status_code=500, detail="Falta la variable de entorno SUPABASE_URL.")
    _DB_ENGINE = build_db_engine(supabase_url)
    return _DB_ENGINE


def build_headless_oauth() -> Optional[SpotifyOAuth]:
    client_id = (os.environ.get("SPOTIPY_CLIENT_ID") or os.environ.get("SPOTIFY_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("SPOTIPY_CLIENT_SECRET") or os.environ.get("SPOTIFY_CLIENT_SECRET") or "").strip()
    redirect_uri = (
        os.environ.get("SPOTIPY_REDIRECT_URI")
        or os.environ.get("SPOTIFY_REDIRECT_URI")
        or "http://127.0.0.1:8501"
    ).strip()
    if not (client_id and client_secret):
        return None
    return SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=SPOTIFY_SCOPE,
        open_browser=False,
        cache_handler=MemoryCacheHandler(),
    )


def get_valid_spotify_token(engine) -> Optional[Dict[str, Any]]:
    """
    Obtiene un access_token válido de Spotify sin usar .spotify_cache ni Streamlit:
    1) Usa el token vigente de app_settings si aún no expira (margen 120s).
    2) Si expiró o no existe, lo renueva mediante app_settings o SPOTIFY_REFRESH_TOKEN.
    """
    db_token = load_db_token(engine)
    now_ts = int(time.time())
    if db_token and db_token.get("access_token"):
        expires_at = int(db_token.get("expires_at") or 0)
        if expires_at > now_ts + 120:
            return db_token

    auth_manager = build_headless_oauth()
    if not auth_manager:
        return db_token

    env_refresh = (
        os.environ.get("SPOTIFY_REFRESH_TOKEN")
        or os.environ.get("SPOTIPY_REFRESH_TOKEN")
        or ""
    ).strip()
    if not env_refresh and not (db_token or {}).get("refresh_token"):
        return db_token

    return resolve_fresh_token(
        auth_manager=auth_manager,
        env_refresh_token=env_refresh,
        engine=engine,
    )


def build_track_spotify_url(track_name: str, artist_name: str, track_uri: Optional[str] = None) -> str:
    if track_uri and isinstance(track_uri, str) and "spotify:track:" in track_uri:
        track_id = track_uri.split(":")[-1].strip()
        if track_id:
            return f"https://open.spotify.com/track/{track_id}"
    query = f"{artist_name} {track_name}".strip()
    return f"https://open.spotify.com/search/{urllib.parse.quote(query)}"


def parse_ts_to_utc_datetime(raw_ts: Any) -> Optional[datetime]:
    if not raw_ts:
        return None
    try:
        norm_str = normalize_ts_utc(raw_ts)
        return datetime.fromisoformat(norm_str)
    except Exception:
        return None


def fetch_feedback_signals(engine) -> List[Dict[str, Any]]:
    try:
        with engine.connect() as conn:
            hits = conn.execute(
                text(
                    """
                    SELECT
                        sr.artist_name,
                        sr.track_name,
                        sr.motor,
                        sr.created_at,
                        COUNT(sh.ts) AS plays_after
                    FROM saved_recommendations sr
                    LEFT JOIN spotify_history sh
                      ON LOWER(TRIM(sr.artist_name)) = LOWER(TRIM(sh.artist_name))
                      AND LOWER(TRIM(sr.track_name)) = LOWER(TRIM(sh.track_name))
                      AND sh.ts > sr.created_at
                    GROUP BY sr.id, sr.artist_name, sr.track_name, sr.motor, sr.created_at
                    HAVING COUNT(sh.ts) >= 2
                    ORDER BY plays_after DESC
                    LIMIT 10
                    """
                )
            ).fetchall()
            return [{"artist": r[0], "track": r[1], "plays": int(r[4])} for r in hits]
    except Exception as exc:
        print(f"Aviso feedback signals: {exc}")
        return []


# ---------------------------------------------------------------------------
# Modelos Pydantic
# ---------------------------------------------------------------------------
class RecommendRequest(BaseModel):
    mode: str = Field(default="seed", description="'seed' o 'profile'")
    motor: str = Field(default="Universal", description="'Universal', 'Last.fm', 'RYM', 'Discogs'")
    period: str = Field(default="All Time", description="'All Time' o año (ej. '2026')")
    base_type: str = Field(default="Artistas", description="'Artistas', 'Canciones' o 'Álbumes'")
    n_selection: int = Field(default=15, ge=5, le=50)
    seed_artist: Optional[str] = None
    seed_reference: Optional[str] = None


class ExportPlaylistRequest(BaseModel):
    name: str
    description: str = ""
    tracks: List[Dict[str, Any]]
    motor: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/api/health")
def api_health():
    db_ok = False
    db_error = None
    spotify_ok = False
    spotify_status = "disconnected"

    try:
        engine = get_db_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_ok = True

        try:
            tok = get_valid_spotify_token(engine)
            if tok and tok.get("access_token"):
                spotify_ok = True
                spotify_status = "connected"
            else:
                spotify_status = "missing_token"
        except Exception as exc:
            spotify_status = f"token_error: {exc}"
    except Exception as exc:
        db_error = str(exc)

    return {
        "status": "ok" if db_ok else "degraded",
        "supabase": {"connected": db_ok, "error": db_error},
        "spotify": {"connected": spotify_ok, "status": spotify_status},
        "runtime": {
            "pandas_loaded": "pandas" in sys.modules,
            "streamlit_loaded": "streamlit" in sys.modules,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        },
    }


@app.get("/api/now-playing")
def api_now_playing():
    engine = get_db_engine()
    try:
        token = get_valid_spotify_token(engine)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Error renovando token de Spotify: {exc}")

    if not token or not token.get("access_token"):
        return {"connected": False, "now_playing": None}

    data = get_currently_playing(token)
    return {"connected": True, "now_playing": data}


@app.post("/api/sync")
def api_sync():
    engine = get_db_engine()
    try:
        token = get_valid_spotify_token(engine)
        if not token or not token.get("access_token"):
            raise HTTPException(status_code=401, detail="No hay token válido de Spotify configurado.")
        fetched, inserted = sync_recent_tracks(token["access_token"], engine)
        return {
            "status": "ok",
            "fetched": fetched,
            "inserted": inserted,
            "skipped": max(0, fetched - inserted),
            "synced_at_utc": datetime.now(timezone.utc).isoformat(),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error ejecutando Live Sync: {exc}")


@app.get("/api/stats")
def api_stats(period: str = Query(default="All Time")):
    engine = get_db_engine()
    is_all_time = (period or "All Time").strip().lower() == "all time"
    params: Dict[str, Any] = {}
    where_period = ""
    where_ranking = "WHERE LOWER(artist_name) != 'mocasines'"

    if not is_all_time:
        try:
            year_int = int(period)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Período inválido: {period}")
        params["year"] = year_int
        where_period = "WHERE year = :year"
        where_ranking = "WHERE year = :year AND LOWER(artist_name) != 'mocasines'"

    try:
        with engine.connect() as conn:
            years_rows = conn.execute(
                text("SELECT DISTINCT year FROM spotify_history WHERE year IS NOT NULL ORDER BY year DESC")
            ).fetchall()
            available_years = [int(r[0]) for r in years_rows if r[0] is not None]

            kpi_row = conn.execute(
                text(
                    f"""
                    SELECT
                        COALESCE(SUM(hours_played), 0) AS total_hours,
                        COUNT(*) AS total_streams,
                        COUNT(DISTINCT artist_name) AS unique_artists,
                        COUNT(DISTINCT track_name) AS unique_tracks
                    FROM spotify_history
                    {where_period}
                    """
                ),
                params,
            ).fetchone()

            top_artists_rows = conn.execute(
                text(
                    f"""
                    SELECT
                        artist_name,
                        COUNT(*) AS streams,
                        ROUND(CAST(COALESCE(SUM(hours_played), 0) AS NUMERIC), 1) AS hours_listened
                    FROM spotify_history
                    {where_ranking}
                    GROUP BY artist_name
                    ORDER BY streams DESC
                    LIMIT 50
                    """
                ),
                params,
            ).fetchall()

            top_songs_rows = conn.execute(
                text(
                    f"""
                    SELECT
                        track_name,
                        artist_name,
                        COUNT(*) AS streams,
                        ROUND(CAST(COALESCE(SUM(hours_played), 0) AS NUMERIC), 1) AS hours_listened
                    FROM spotify_history
                    {where_ranking}
                    GROUP BY track_name, artist_name
                    ORDER BY streams DESC
                    LIMIT 50
                    """
                ),
                params,
            ).fetchall()

            top_albums_rows = conn.execute(
                text(
                    f"""
                    SELECT
                        album_name,
                        artist_name,
                        COUNT(*) AS streams,
                        ROUND(CAST(COALESCE(SUM(hours_played), 0) AS NUMERIC), 1) AS hours_listened
                    FROM spotify_history
                    {where_ranking}
                    GROUP BY album_name, artist_name
                    ORDER BY streams DESC
                    LIMIT 50
                    """
                ),
                params,
            ).fetchall()

        return {
            "period": "All Time" if is_all_time else str(params["year"]),
            "available_years": available_years,
            "kpis": {
                "total_hours": round(float(kpi_row[0] or 0), 1),
                "total_streams": int(kpi_row[1] or 0),
                "unique_artists": int(kpi_row[2] or 0),
                "unique_tracks": int(kpi_row[3] or 0),
            },
            "top_artists": [
                {
                    "rank": idx,
                    "artist": r[0],
                    "streams": int(r[1]),
                    "hours_listened": float(r[2] or 0),
                }
                for idx, r in enumerate(top_artists_rows, start=1)
            ],
            "top_songs": [
                {
                    "rank": idx,
                    "song": r[0],
                    "artist": r[1],
                    "streams": int(r[2]),
                    "hours_listened": float(r[3] or 0),
                }
                for idx, r in enumerate(top_songs_rows, start=1)
            ],
            "top_albums": [
                {
                    "rank": idx,
                    "album": r[0],
                    "artist": r[1],
                    "streams": int(r[2]),
                    "hours_listened": float(r[3] or 0),
                }
                for idx, r in enumerate(top_albums_rows, start=1)
            ],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error consultando estadísticas: {exc}")


@app.get("/api/forgotten-gems")
def api_forgotten_gems(
    period: str = Query(default="All Time"),
    limit: int = Query(default=200, ge=1, le=2000),
):
    engine = get_db_engine()
    is_all_time = (period or "All Time").strip().lower() == "all time"
    params: Dict[str, Any] = {}
    where_clause = "WHERE LOWER(artist_name) != 'mocasines'"

    if not is_all_time:
        try:
            params["year"] = int(period)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Período inválido: {period}")
        where_clause += " AND year = :year"

    try:
        with engine.connect() as conn:
            max_ts_row = conn.execute(
                text(f"SELECT MAX(ts) FROM spotify_history {where_clause}"),
                params,
            ).fetchone()
            max_ts_raw = max_ts_row[0] if max_ts_row else None
            if not max_ts_raw:
                return {"period": period, "total_gems": 0, "gems": []}

            max_dt = parse_ts_to_utc_datetime(max_ts_raw)
            if not max_dt:
                return {"period": period, "total_gems": 0, "gems": []}

            # 18 meses ≈ 548 días
            cutoff_str = (max_dt - timedelta(days=548)).strftime("%Y-%m-%d %H:%M:%S+00:00")
            params["cutoff_ts"] = cutoff_str

            rows = conn.execute(
                text(
                    f"""
                    SELECT
                        artist_name,
                        track_name,
                        COUNT(*) AS total_plays,
                        MAX(ts) AS last_played,
                        MIN(track_uri) AS track_uri
                    FROM spotify_history
                    {where_clause}
                    GROUP BY track_name, artist_name
                    HAVING COUNT(*) > 15 AND MAX(ts) < :cutoff_ts
                    ORDER BY total_plays DESC
                    """
                ),
                params,
            ).fetchall()

        gems = []
        for idx, r in enumerate(rows[:limit], start=1):
            lp_dt = parse_ts_to_utc_datetime(r[3])
            lp_str = lp_dt.strftime("%Y-%m-%d") if lp_dt else str(r[3]).split(" ")[0]
            gems.append(
                {
                    "rank": idx,
                    "artist_name": r[0],
                    "track_name": r[1],
                    "total_plays": int(r[2]),
                    "last_played": lp_str,
                    "track_uri": r[4],
                    "spotify_url": build_track_spotify_url(r[1], r[0], r[4]),
                }
            )

        return {
            "period": period,
            "total_gems": len(rows),
            "returned": len(gems),
            "gems": gems,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error consultando gemas olvidadas: {exc}")


@app.post("/api/recommend")
def api_recommend(req: RecommendRequest):
    engine = get_db_engine()

    mode_lower = (req.mode or "seed").strip().lower()
    is_seed_mode = mode_lower in ("seed", "semilla", "por artista específico (semilla)", "artist")
    clean_seed = (req.seed_artist or "").strip() if is_seed_mode else None
    clean_seed_ref = (req.seed_reference or "").strip() or None if is_seed_mode else None

    if is_seed_mode and not clean_seed:
        raise HTTPException(status_code=400, detail="Debes indicar 'seed_artist' cuando mode='seed'.")

    motor_map = {
        "universal": "Universal",
        "explorador universal": "Universal",
        "last.fm": "Last.fm",
        "red last.fm": "Last.fm",
        "rym": "RYM",
        "nicho crítico (rym)": "RYM",
        "discogs": "Discogs",
        "créditos y estudio (discogs)": "Discogs",
    }
    motor = motor_map.get((req.motor or "Universal").strip().lower(), req.motor)

    is_all_time = (req.period or "All Time").strip().lower() == "all time"
    period_params: Dict[str, Any] = {}
    where_period = "WHERE LOWER(artist_name) != 'mocasines'"
    if not is_all_time:
        try:
            period_params["year"] = int(req.period)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Período inválido: {req.period}")
        where_period += " AND year = :year"

    try:
        # 1. Consultas independientes de historial, diario y huella de semilla
        lista_historica: List[str] = []
        lista_guardados: List[str] = []
        seed_user_tracks: List[Dict[str, Any]] = []
        lista_current_year: List[str] = []
        top_n_records: List[Dict[str, Any]] = []
        trend_records: List[Dict[str, Any]] = []

        current_year = datetime.now(get_chile_tz()).year

        with engine.connect() as conn:
            hist_rows = conn.execute(text("SELECT DISTINCT artist_name FROM spotify_history")).fetchall()
            lista_historica = [r[0] for r in hist_rows if r[0]]

            try:
                saved_rows = conn.execute(text("SELECT DISTINCT artist_name FROM saved_recommendations")).fetchall()
                lista_guardados = [r[0] for r in saved_rows if r[0]]
            except Exception:
                lista_guardados = []

            cy_rows = conn.execute(
                text("SELECT DISTINCT artist_name FROM spotify_history WHERE year = :cy"),
                {"cy": current_year},
            ).fetchall()
            lista_current_year = [r[0] for r in cy_rows if r[0]]

            if clean_seed:
                s_rows = conn.execute(
                    text(
                        """
                        SELECT track_name, album_name, COUNT(*) AS plays
                        FROM spotify_history
                        WHERE LOWER(TRIM(artist_name)) = LOWER(TRIM(:seed))
                        GROUP BY track_name, album_name
                        ORDER BY plays DESC
                        LIMIT 12
                        """
                    ),
                    {"seed": clean_seed},
                ).fetchall()
                seed_user_tracks = [
                    {"track": r[0], "album": r[1] or "", "plays": int(r[2])}
                    for r in s_rows
                    if r[0]
                ]
            else:
                # Modo Perfil: calcular top_n y vector de obsesión (30 días) en SQL directo
                n_lim = int(req.n_selection)
                if req.base_type == "Canciones":
                    top_rows = conn.execute(
                        text(
                            f"""
                            SELECT track_name, artist_name, COUNT(*) AS play_count
                            FROM spotify_history
                            {where_period}
                            GROUP BY track_name, artist_name
                            ORDER BY play_count DESC
                            LIMIT :lim
                            """
                        ),
                        {**period_params, "lim": n_lim},
                    ).fetchall()
                    top_n_records = [
                        {"track_name": r[0], "artist_name": r[1], "Play_Count": int(r[2])}
                        for r in top_rows
                    ]
                elif req.base_type == "Álbumes":
                    top_rows = conn.execute(
                        text(
                            f"""
                            SELECT album_name, artist_name, COUNT(*) AS play_count
                            FROM spotify_history
                            {where_period}
                            GROUP BY album_name, artist_name
                            ORDER BY play_count DESC
                            LIMIT :lim
                            """
                        ),
                        {**period_params, "lim": n_lim},
                    ).fetchall()
                    top_n_records = [
                        {"album_name": r[0], "artist_name": r[1], "Play_Count": int(r[2])}
                        for r in top_rows
                    ]
                else:
                    top_rows = conn.execute(
                        text(
                            f"""
                            SELECT artist_name, COUNT(*) AS play_count
                            FROM spotify_history
                            {where_period}
                            GROUP BY artist_name
                            ORDER BY play_count DESC
                            LIMIT :lim
                            """
                        ),
                        {**period_params, "lim": n_lim},
                    ).fetchall()
                    top_n_records = [
                        {"artist_name": r[0], "Play_Count": int(r[1])}
                        for r in top_rows
                    ]

                max_ts_row = conn.execute(
                    text(f"SELECT MAX(ts) FROM spotify_history {where_period}"),
                    period_params,
                ).fetchone()
                max_dt = parse_ts_to_utc_datetime(max_ts_row[0]) if max_ts_row else None
                if max_dt:
                    cutoff_30 = (max_dt - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S+00:00")
                    recent_params = {**period_params, "cutoff_30": cutoff_30}
                    if req.base_type == "Canciones":
                        t_rows = conn.execute(
                            text(
                                f"""
                                SELECT track_name, artist_name,
                                       COUNT(*) AS play_count,
                                       COUNT(DISTINCT SUBSTR(CAST(ts AS TEXT), 1, 10)) AS days_active,
                                       COALESCE(SUM(hours_played), 0) AS hours_played
                                FROM spotify_history
                                {where_period} AND ts >= :cutoff_30
                                GROUP BY track_name, artist_name
                                """
                            ),
                            recent_params,
                        ).fetchall()
                        raw_trend = [
                            {
                                "track_name": r[0],
                                "artist_name": r[1],
                                "play_count": int(r[2]),
                                "days_active": int(r[3] or 1),
                                "hours_played": float(r[4] or 0),
                            }
                            for r in t_rows
                        ]
                    elif req.base_type == "Álbumes":
                        t_rows = conn.execute(
                            text(
                                f"""
                                SELECT album_name, artist_name,
                                       COUNT(*) AS play_count,
                                       COUNT(DISTINCT SUBSTR(CAST(ts AS TEXT), 1, 10)) AS days_active,
                                       COALESCE(SUM(hours_played), 0) AS hours_played
                                FROM spotify_history
                                {where_period} AND ts >= :cutoff_30
                                GROUP BY album_name, artist_name
                                """
                            ),
                            recent_params,
                        ).fetchall()
                        raw_trend = [
                            {
                                "album_name": r[0],
                                "artist_name": r[1],
                                "play_count": int(r[2]),
                                "days_active": int(r[3] or 1),
                                "hours_played": float(r[4] or 0),
                            }
                            for r in t_rows
                        ]
                    else:
                        t_rows = conn.execute(
                            text(
                                f"""
                                SELECT artist_name,
                                       COUNT(*) AS play_count,
                                       COUNT(DISTINCT SUBSTR(CAST(ts AS TEXT), 1, 10)) AS days_active,
                                       COALESCE(SUM(hours_played), 0) AS hours_played
                                FROM spotify_history
                                {where_period} AND ts >= :cutoff_30
                                GROUP BY artist_name
                                """
                            ),
                            recent_params,
                        ).fetchall()
                        raw_trend = [
                            {
                                "artist_name": r[0],
                                "play_count": int(r[1]),
                                "days_active": int(r[2] or 1),
                                "hours_played": float(r[3] or 0),
                            }
                            for r in t_rows
                        ]

                    filtered_trend = [r for r in raw_trend if r["play_count"] > 1] or raw_trend
                    for r in filtered_trend:
                        r["obsession_score"] = round(
                            r["play_count"] * (1.0 + 0.5 * (r["days_active"] - 1)) + (r["hours_played"] * 2.0),
                            1,
                        )
                    filtered_trend.sort(key=lambda x: x["obsession_score"], reverse=True)
                    trend_records = filtered_trend[:n_lim]

        confirmed_hits = fetch_feedback_signals(engine)
        token_info = None
        try:
            token_info = get_valid_spotify_token(engine)
        except Exception as exc:
            print(f"Aviso token Spotify en recommend: {exc}")

        # 2. Pasada principal (estrictamente 0 reproducciones históricas)
        meta_out: Dict[str, Any] = {}
        rec_kwargs = {
            "top_df": top_n_records if not is_seed_mode else None,
            "engine": motor,
            "base_type": req.base_type,
            "num_recommendations": 30,
            "artistas_historicos": lista_historica,
            "artistas_2026": lista_current_year,
            "trend_df": trend_records if not is_seed_mode else None,
            "artistas_guardados": lista_guardados,
            "confirmed_hits": confirmed_hits,
            "seed_artist": clean_seed,
            "seed_user_tracks": seed_user_tracks,
            "seed_reference": clean_seed_ref,
            "metadata_out": meta_out,
        }

        candidates = get_recommendations(**rec_kwargs)

        blocked_pool_set = set()
        for a in lista_historica + lista_guardados:
            if a:
                na = normalize_name(a)
                if na:
                    blocked_pool_set.add(na)
                blocked_pool_set.update(get_artist_variations(a))

        verify_target = 18 if motor == "Universal" else 10
        recs = filter_unsaved_tracks(
            token_info,
            candidates,
            target_count=verify_target,
            blocked_pool=blocked_pool_set,
            seed_artist=clean_seed,
            existing_artists=[],
        ) if candidates else []

        # 3. Bucle de auto-recuperación (hasta 3 pasadas estrictas de 0 plays)
        seen_artists_so_far = set(
            [r.get("artist", "") for r in recs if r.get("artist")]
            + [c.get("artist", "") for c in (candidates or []) if c.get("artist")]
        )
        attempt = 0
        while len(recs) < 10 and attempt < 3:
            attempt += 1
            needed = 10 - len(recs)
            try:
                recovery_kwargs = dict(rec_kwargs)
                recovery_kwargs["exclude_artists"] = set(seen_artists_so_far)
                recovery_kwargs["metadata_out"] = {}
                rec_cands = get_recommendations(**recovery_kwargs)
                if not rec_cands:
                    break
                for c in rec_cands:
                    if c.get("artist"):
                        seen_artists_so_far.add(c.get("artist"))
                existing_artists_list = [r.get("artist") for r in recs if r.get("artist")]
                more_recs = filter_unsaved_tracks(
                    token_info,
                    rec_cands,
                    target_count=needed,
                    blocked_pool=blocked_pool_set,
                    seed_artist=clean_seed,
                    existing_artists=existing_artists_list,
                )
                for mr in more_recs:
                    if len(recs) < 10:
                        mr_norm = normalize_name(mr.get("artist", ""))
                        if not any(normalize_name(r.get("artist", "")) == mr_norm for r in recs):
                            recs.append(mr)
                            seen_artists_so_far.add(mr.get("artist", ""))
            except Exception as exc:
                print(f"Aviso en recuperación #{attempt}: {exc}")
                break

        # 3.5 Etapa 2 (Critic / Re-ranking) exclusiva del Explorador Universal cuando sobreviven > 10 tracks
        if motor == "Universal" and len(recs) > 10:
            recs = critic_rerank_recommendations(
                recs,
                sonic_blueprint=meta_out.get("sonic_blueprint"),
                sonic_clusters=meta_out.get("sonic_clusters"),
                seed_artist=clean_seed,
                seed_reference=clean_seed_ref,
                target_count=10,
                metadata_out=meta_out,
            )

        # 4. Pasada de Rescate Condicional (Tiered Fallback >= 6 meses, tope máx. 3)
        # Aplica a los 4 motores (Universal, Last.fm, RYM, Discogs), tanto en Modo Semilla como en Modo Perfil y Tendencias.
        if len(recs) < 10:
            try:
                rescue_needed = min(10 - len(recs), 3)
                cutoff_180d = datetime.now(timezone.utc) - timedelta(days=180)
                recent_artists_180d = set()
                old_artists_180d = set()
                blocked_tracks_set = set()

                with engine.connect() as conn:
                    art_ts_rows = conn.execute(
                        text("SELECT artist_name, MAX(ts) AS last_played FROM spotify_history GROUP BY artist_name")
                    ).fetchall()
                    for r_art, r_lp in art_ts_rows:
                        if not r_art:
                            continue
                        lp_dt = parse_ts_to_utc_datetime(r_lp)
                        if lp_dt and lp_dt >= cutoff_180d:
                            recent_artists_180d.add(r_art)
                        else:
                            old_artists_180d.add(r_art)

                    trk_rows = conn.execute(
                        text("SELECT DISTINCT track_name, track_uri FROM spotify_history")
                    ).fetchall()
                    for r_tn, r_uri in trk_rows:
                        if r_tn:
                            blocked_tracks_set.add(r_tn)
                        if r_uri:
                            blocked_tracks_set.add(r_uri)

                    try:
                        saved_trk_rows = conn.execute(
                            text("SELECT DISTINCT track_name FROM saved_recommendations")
                        ).fetchall()
                        for (r_stn,) in saved_trk_rows:
                            if r_stn:
                                blocked_tracks_set.add(r_stn)
                    except Exception:
                        pass

                profile_base_artists = set()
                if not is_seed_mode:
                    for r in top_n_records + trend_records:
                        if r.get("artist_name"):
                            profile_base_artists.add(r["artist_name"])

                hard_blocked_artists = (
                    set(recent_artists_180d)
                    | set(lista_guardados)
                    | set(seen_artists_so_far)
                    | profile_base_artists
                )
                if clean_seed:
                    hard_blocked_artists.add(clean_seed)

                hard_blocked_norms = {normalize_name(a) for a in hard_blocked_artists if a}
                reconnection_artists = [
                    a for a in old_artists_180d if normalize_name(a) not in hard_blocked_norms
                ]

                rescue_candidates = get_reconnection_fallback_recommendations(
                    seed_artist=clean_seed,
                    needed_count=rescue_needed,
                    hard_blocked_artists=hard_blocked_artists,
                    reconnection_artists=reconnection_artists,
                    blocked_tracks=blocked_tracks_set,
                    seed_user_tracks=seed_user_tracks if is_seed_mode else None,
                    exclude_artists=seen_artists_so_far,
                    seed_reference=clean_seed_ref,
                    engine=motor,
                    top_df=top_n_records if not is_seed_mode else None,
                    trend_df=trend_records if not is_seed_mode else None,
                    base_type=req.base_type,
                )
                if rescue_candidates:
                    existing_artists_list = [r.get("artist") for r in recs if r.get("artist")]
                    rescue_verified = filter_unsaved_tracks(
                        token_info,
                        rescue_candidates,
                        target_count=rescue_needed,
                        blocked_pool=hard_blocked_artists,
                        seed_artist=clean_seed,
                        existing_artists=existing_artists_list,
                        allow_reconnection=True,
                        blocked_tracks=blocked_tracks_set,
                    )
                    for rv in rescue_verified:
                        if len(recs) < 10:
                            rv_norm = normalize_name(rv.get("artist", ""))
                            if not any(normalize_name(r.get("artist", "")) == rv_norm for r in recs):
                                recs.append(rv)
                                seen_artists_so_far.add(rv.get("artist", ""))
            except Exception as exc:
                print(f"Aviso en pasada de rescate: {exc}")

        # 5. Guardar recomendaciones verificadas en saved_recommendations (Diario)
        if recs:
            try:
                with engine.begin() as conn:
                    for rec in recs:
                        conn.execute(
                            text(
                                """
                                INSERT INTO saved_recommendations
                                (motor, artist_name, track_name, reason, badge, spotify_url, cover_url)
                                VALUES (:motor, :artist_name, :track_name, :reason, :badge, :spotify_url, :cover_url)
                                """
                            ),
                            {
                                "motor": motor,
                                "artist_name": rec.get("artist", "Desconocido"),
                                "track_name": rec.get("item", "Desconocido"),
                                "reason": rec.get("reason", ""),
                                "badge": rec.get("badge", ""),
                                "spotify_url": rec.get("spotify_url", ""),
                                "cover_url": rec.get("cover_url", ""),
                            },
                        )
            except Exception as exc:
                print(f"Aviso guardando en saved_recommendations: {exc}")

        return {
            "count": len(recs),
            "mode": "seed" if is_seed_mode else "profile",
            "motor": motor,
            "period": req.period,
            "seed_artist": clean_seed,
            "seed_reference": clean_seed_ref,
            "sonic_blueprint": meta_out.get("sonic_blueprint"),
            "recommendations": recs,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error generando recomendaciones: {exc}")


@app.post("/api/export-playlist")
def api_export_playlist(req: ExportPlaylistRequest):
    engine = get_db_engine()
    if not req.tracks:
        raise HTTPException(status_code=400, detail="La lista de 'tracks' no puede estar vacía.")
    try:
        token = get_valid_spotify_token(engine)
        if not token or not token.get("access_token"):
            raise HTTPException(status_code=401, detail="No hay token válido de Spotify configurado.")
        playlist_url = create_spotify_playlist(
            playlist_name=req.name,
            description=req.description,
            tracks_info=req.tracks,
            token_info=token,
            motor=req.motor,
        )
        return {"status": "ok", "name": req.name, "playlist_url": playlist_url}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error exportando playlist a Spotify: {exc}")


@app.get("/api/diary")
def api_diary(
    motor: str = Query(default="Todos"),
    limit: int = Query(default=100, ge=1, le=500),
):
    engine = get_db_engine()
    try:
        with engine.connect() as conn:
            motors_rows = conn.execute(
                text(
                    "SELECT DISTINCT motor FROM saved_recommendations "
                    "WHERE motor IS NOT NULL ORDER BY motor ASC"
                )
            ).fetchall()
            available_motors = ["Todos"] + [r[0] for r in motors_rows if r[0]]

            if motor and motor.strip().lower() != "todos":
                rows = conn.execute(
                    text(
                        """
                        SELECT id, created_at, motor, artist_name, track_name, reason, badge, spotify_url, cover_url
                        FROM saved_recommendations
                        WHERE motor = :motor
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"motor": motor.strip(), "lim": limit},
                ).fetchall()
            else:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, created_at, motor, artist_name, track_name, reason, badge, spotify_url, cover_url
                        FROM saved_recommendations
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                ).fetchall()

        entries = [
            {
                "id": r[0],
                "created_at": str(r[1]).split(".")[0] if r[1] is not None else None,
                "motor": r[2],
                "artist_name": r[3],
                "track_name": r[4],
                "reason": r[5],
                "badge": r[6],
                "spotify_url": r[7],
                "cover_url": r[8],
            }
            for r in rows
        ]

        return {
            "motor_filter": motor,
            "available_motors": available_motors,
            "count": len(entries),
            "entries": entries,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error consultando el diario: {exc}")

from google import genai
from google.genai import types
import json
import os
import requests
import random
from dotenv import load_dotenv

load_dotenv()

DEFAULT_MODELS_CASCADE = [
    'gemini-3.8-flash',
    'gemini-helium',
    'gemini-3.5-flash',
    'gemini-3.5-flash-lite',
    'gemini-3.1-flash-lite',
]


def _resolve_gemini_api_key():
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        try:
            import streamlit as st
            if hasattr(st, 'secrets'):
                api_key = st.secrets.get("GEMINI_API_KEY")
        except Exception:
            pass
    return api_key


_MODEL_COOLDOWN_UNTIL = {}


def _generate_json_with_cascade(api_key, prompt, models=None, temperature=0.55):
    """
    Ejecuta generate_content usando el SDK oficial google-genai con cascada de modelos,
    timeout acotado (20s para protección contra 503/spikes en Vercel), circuit-breaker
    corto (120s) por modelo caído, temperature explícita y salida JSON estricta.
    Retorna (texto, modelo_usado).
    """
    import time as _time
    client = genai.Client(api_key=api_key, http_options={"timeout": 20000})
    cascade = list(models or DEFAULT_MODELS_CASCADE)
    now = _time.time()
    # Priorizar modelos sanos y dejar en la cola los que fallaron en los últimos 120s
    healthy = [m for m in cascade if _MODEL_COOLDOWN_UNTIL.get(m, 0) <= now]
    cooling = [m for m in cascade if _MODEL_COOLDOWN_UNTIL.get(m, 0) > now]
    ordered_cascade = healthy + cooling

    last_error = None
    for model_name in ordered_cascade:
        try:
            cfg_kwargs = {
                "temperature": temperature,
                "response_mime_type": "application/json",
            }
            if model_name in ("gemini-3.8-flash", "gemini-helium"):
                cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )
            text_out = getattr(response, "text", None)
            if text_out:
                _MODEL_COOLDOWN_UNTIL.pop(model_name, None)
                return text_out, model_name
        except Exception as e:
            last_error = e
            err_s = str(e)
            if any(code in err_s for code in ("404", "503", "504", "DEADLINE_EXCEEDED", "UNAVAILABLE", "NOT_FOUND")):
                _MODEL_COOLDOWN_UNTIL[model_name] = _time.time() + 120
            print(f"Aviso: Modelo '{model_name}' falló ({e}). Probando siguiente alternativa...")
            continue
    raise RuntimeError(f"Error comunicando con Gemini. Todos los modelos fallaron. Último error: {last_error}")

def normalize_name(name):
    """Normaliza un nombre de artista para comparaciones estrictas e infalibles."""
    n = str(name).lower().strip()
    if n.startswith("the "):
        n = n[4:]
    return "".join(c for c in n if c.isalnum() or c.isspace()).strip()

BAND_SUFFIXES = [
    'experiment', 'trio', 'quartet', 'quintet', 'sextet', 'octet',
    'band', 'orchestra', 'arkestra', 'collective', 'project', 'ensemble',
    'group', 'sound system', 'big band', 'syndicate'
]

def get_artist_variations(name):
    """
    Genera un conjunto de variantes canónicas de un artista para comparaciones robustas:
    - Normalización básica.
    - Remoción de sufijos de bandas/ensambles ('experiment', 'trio', etc.).
    - Descomposición de colaboraciones ('&', 'feat.', 'with', etc.).
    """
    if not name:
        return set()
    norm = normalize_name(name)
    if not norm:
        return set()
    variants = {norm}
    
    # Remoción de sufijos
    for suff in BAND_SUFFIXES:
        if norm.endswith(' ' + suff):
            base = norm[:-len(suff)-1].strip()
            if len(base) >= 3:
                variants.add(base)
                
    # Descomposición de colaboraciones
    import re
    parts = re.split(r'\s+(?:&|and|feat\.?|ft\.?|featuring|with|x)\s+|,', str(name), flags=re.IGNORECASE)
    for p in parts:
        p_norm = normalize_name(p)
        if len(p_norm) >= 3:
            variants.add(p_norm)
            for suff in BAND_SUFFIXES:
                if p_norm.endswith(' ' + suff):
                    base = p_norm[:-len(suff)-1].strip()
                    if len(base) >= 3:
                        variants.add(base)
                        
    return variants

def is_seed_conflict(cand_name, seed_name):
    """
    Detecta de forma infalible si cand_name corresponde al artista semilla,
    sea en solitario, proyecto paralelo, featuring o colaboración.
    """
    if not seed_name or not cand_name:
        return False
    import re
    s_norm = normalize_name(seed_name)
    c_norm = normalize_name(cand_name)
    if not s_norm or not c_norm:
        return False
    if s_norm == c_norm:
        return True
        
    pattern_s = r'\b' + re.escape(s_norm) + r'\b'
    pattern_c = r'\b' + re.escape(c_norm) + r'\b'
    if re.search(pattern_s, c_norm) or re.search(pattern_c, s_norm):
        return True
        
    c_vars = get_artist_variations(cand_name)
    if s_norm in c_vars:
        return True
        
    return False

def is_artist_blocked(cand_name, blocked_pool):
    """
    Verifica si el artista o cualquiera de sus variantes (incluyendo proyectos
    derivados como 'Robert Glasper Experiment') figura en el conjunto de bloqueo.
    """
    if not cand_name or not blocked_pool:
        return False
    vars = get_artist_variations(cand_name)
    return any(v in blocked_pool for v in vars)

def get_lastfm_multi_seed_candidates(seed_artists, api_key, blocked_set, limit=35):
    """
    Algoritmo de Intersección Multi-Semilla (Puentes Sonoros):
    1. Para cada artista semilla reciente, consulta 100 similares en Last.fm con su match score.
    2. Descarta inmediatamente en Python cualquier artista que exista en blocked_set (historia + diario).
    3. Agrupa por candidato. Si aparece en múltiples semillas, calcula:
       affinity_score = sum(matches) * (1 + 0.35 * (count_seeds - 1))
    4. Retorna el Top candidatos ordenados por affinity_score descendente con sus artistas puente.
    """
    candidates = {} # norm_name: {'name': original_name, 'matches': [], 'seeds': []}
    
    for seed in seed_artists[:8]:
        try:
            url = f"http://ws.audioscrobbler.com/2.0/?method=artist.getsimilar&artist={requests.utils.quote(seed)}&api_key={api_key}&format=json&limit=100"
            resp = requests.get(url, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                similars = data.get('similarartists', {}).get('artist', [])
                for sim in similars:
                    name = sim.get('name')
                    try:
                        match_val = float(sim.get('match', 0.0))
                    except (ValueError, TypeError):
                        match_val = 0.0
                        
                    if not name or match_val <= 0.0:
                        continue
                        
                    norm = normalize_name(name)
                    # FILTRO DURO EN PYTHON: 0 plays en historia y nunca antes recomendado
                    if is_artist_blocked(name, blocked_set):
                        continue
                        
                    if norm not in candidates:
                        candidates[norm] = {
                            'name': name,
                            'matches': [],
                            'seeds': []
                        }
                    candidates[norm]['matches'].append(match_val)
                    candidates[norm]['seeds'].append(seed)
        except Exception:
            continue

    scored_candidates = []
    for norm, info in candidates.items():
        count_seeds = len(info['seeds'])
        affinity_score = sum(info['matches']) * (1.0 + 0.35 * (count_seeds - 1))
        scored_candidates.append({
            'name': info['name'],
            'affinity_score': affinity_score,
            'seeds': info['seeds']
        })

    scored_candidates.sort(key=lambda x: x['affinity_score'], reverse=True)
    return scored_candidates[:limit]

def fetch_artist_top_tracks(artist_name, api_key, limit=2):
    """
    Obtiene los tracks oficiales más reproducidos de un artista en Last.fm con retry
    y backoff para protegerse de micro-cortes y rate limits (límite de ~5 req/s).
    """
    import time
    tracks = []
    if not artist_name or not api_key:
        return tracks
        
    url = f"http://ws.audioscrobbler.com/2.0/?method=artist.gettoptracks&artist={requests.utils.quote(artist_name)}&api_key={api_key}&format=json&limit={limit}"
    for attempt in range(2):
        try:
            resp = requests.get(url, timeout=3.5)
            if resp.status_code == 200:
                raw_tracks = resp.json().get('toptracks', {}).get('track', [])
                if isinstance(raw_tracks, dict):
                    raw_tracks = [raw_tracks]
                for t in raw_tracks:
                    t_name = t.get('name')
                    if t_name and t_name not in tracks:
                        tracks.append(t_name)
                if tracks:
                    break
            elif resp.status_code == 429:
                time.sleep(0.2)
        except Exception:
            time.sleep(0.15)
    return tracks[:limit]

def enrich_candidates_with_top_tracks(candidates, api_key, max_candidates=25, tracks_per_artist=2):
    """
    Toma los mejores candidatos y consulta en paralelo sus canciones más representativas
    en Last.fm utilizando max_workers=4 para respetar estrictamente el umbral de ~5 req/s.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    top_cands = candidates[:max_candidates]
    if not api_key or not top_cands:
        return top_cands
        
    enriched = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        future_to_cand = {
            executor.submit(fetch_artist_top_tracks, c['name'], api_key, tracks_per_artist): c
            for c in top_cands
        }
        for future in as_completed(future_to_cand):
            c = future_to_cand[future]
            try:
                tracks = future.result()
            except Exception:
                tracks = []
            c_copy = dict(c)
            c_copy['top_tracks'] = tracks
            enriched.append(c_copy)
            
    # Restaurar orden original de afinidad
    name_order = {c['name']: idx for idx, c in enumerate(top_cands)}
    enriched.sort(key=lambda x: name_order.get(x['name'], 999))
    return enriched

def clean_html(text):
    """Limpia etiquetas HTML y enlaces de textos de APIs."""
    import re
    if not text:
        return ""
    clean = re.sub(r'<a\b[^>]*>(.*?)</a>', '', text, flags=re.IGNORECASE)
    clean = re.sub(r'<[^>]+>', '', clean)
    return " ".join(clean.split()).strip()

def profile_seed_artist(seed_artist, lastfm_api_key):
    """
    Realiza una radiografía completa del artista semilla en Last.fm:
    - Biografía y contexto (integrantes, origen, proyectos paralelos).
    - Etiquetas / Microgéneros.
    - Canciones canónicas más escuchadas.
    - Artistas similares de la escena.
    """
    profile = {
        'bio': '',
        'tags': [],
        'top_tracks': [],
        'similar_peers': []
    }
    if not lastfm_api_key or not seed_artist:
        return profile
        
    try:
        url_info = f"http://ws.audioscrobbler.com/2.0/?method=artist.getinfo&artist={requests.utils.quote(seed_artist)}&api_key={lastfm_api_key}&format=json"
        resp_info = requests.get(url_info, timeout=5)
        if resp_info.status_code == 200:
            d = resp_info.json().get('artist', {})
            raw_bio = d.get('bio', {}).get('summary', '')
            profile['bio'] = clean_html(raw_bio)
            
            tags_list = d.get('tags', {}).get('tag', [])
            profile['tags'] = [t['name'] for t in tags_list if t.get('name')][:6]
            
            sim_list = d.get('similar', {}).get('artist', [])
            profile['similar_peers'] = [
                s['name'] for s in sim_list 
                if s.get('name') and not is_seed_conflict(s['name'], seed_artist)
            ][:8]
    except Exception as e:
        print(f"Aviso: Error obteniendo info de Last.fm para '{seed_artist}': {e}")
        
    try:
        url_tracks = f"http://ws.audioscrobbler.com/2.0/?method=artist.gettoptracks&artist={requests.utils.quote(seed_artist)}&api_key={lastfm_api_key}&format=json&limit=5"
        resp_tracks = requests.get(url_tracks, timeout=5)
        if resp_tracks.status_code == 200:
            tracks_list = resp_tracks.json().get('toptracks', {}).get('track', [])
            profile['top_tracks'] = [t['name'] for t in tracks_list if t.get('name')][:5]
    except Exception as e:
        print(f"Aviso: Error obteniendo top tracks de Last.fm para '{seed_artist}': {e}")
        
    return profile

def get_lastfm_single_seed_candidates(seed_artist, api_key, blocked_set, limit=50):
    """
    Obtiene los artistas similares a un único artista semilla desde Last.fm (solicitando hasta 250),
    filtrando estrictamente contra el historial del usuario (0 reproducciones previas) y eliminando
    cualquier conflicto o proyecto colaborativo con la semilla.
    """
    candidates = []
    try:
        url = f"http://ws.audioscrobbler.com/2.0/?method=artist.getsimilar&artist={requests.utils.quote(seed_artist)}&api_key={api_key}&format=json&limit=250"
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            similars = data.get('similarartists', {}).get('artist', [])
            for sim in similars:
                name = sim.get('name')
                try:
                    match_val = float(sim.get('match', 0.0))
                except (ValueError, TypeError):
                    match_val = 0.0
                if not name or match_val <= 0.0:
                    continue
                # Filtro 1: Conflicto con la semilla (solitario, feat, collab)
                if is_seed_conflict(name, seed_artist):
                    continue
                # Filtro 2: Bloqueo estricto por historial y diario (incluyendo variantes como Trío o Experiment)
                if is_artist_blocked(name, blocked_set):
                    continue
                candidates.append({
                    'name': name,
                    'affinity_score': match_val,
                    'seeds': [seed_artist]
                })
    except Exception as e:
        print(f"Error fetching Last.fm single seed for '{seed_artist}': {e}")
        
    candidates.sort(key=lambda x: x['affinity_score'], reverse=True)
    return candidates[:limit]

GENERIC_LASTFM_TAGS = {
    'pop', 'rock', 'latin', 'seen live', 'male vocalists', 'female vocalists',
    'singer-songwriter', 'american', 'british', 'uk', 'usa', 'spanish',
    'mexican', 'french', 'japanese', 'brazilian', 'favorites', 'favourites',
    'music', '80s', '90s', '00s', '70s', '60s', '2000s', '2010s', '2020s',
    'alternative', 'indie', 'electronic', 'love', 'awesome', 'beautiful'
}

def get_universal_seed_hybrid_pool(seed_artist, seed_tags, api_key, blocked_set, target_size=38):
    """
    Construye un pool híbrido pre-filtrado (0 reproducciones) exclusivo para
    Explorador Universal en Modo Semilla combinando:
    - Fuente A: artist.getsimilar (limit=150)
    - Fuente B: tag.gettopartists (limit=40 por cada uno de los 2-3 micro-tags más específicos)
    Enriquece los mejores 30-35 sobrevivientes con sus 2 tracks más scrobbleados (max_workers=4).
    """
    seen_norms = set()
    source_a = []
    source_b = []

    # Fuente A: artist.getsimilar (limit=150)
    try:
        url_sim = f"http://ws.audioscrobbler.com/2.0/?method=artist.getsimilar&artist={requests.utils.quote(seed_artist)}&api_key={api_key}&format=json&limit=150"
        resp = requests.get(url_sim, timeout=8)
        if resp.status_code == 200:
            for sim in resp.json().get('similarartists', {}).get('artist', []):
                name = sim.get('name')
                if not name:
                    continue
                norm = normalize_name(name)
                if not norm or norm in seen_norms:
                    continue
                if is_seed_conflict(name, seed_artist) or is_artist_blocked(name, blocked_set):
                    continue
                seen_norms.add(norm)
                source_a.append({'name': name, 'source': 'similar'})
    except Exception as e:
        print(f"Aviso Fuente A (getsimilar) para '{seed_artist}': {e}")

    # Fuente B: tag.gettopartists (2-3 micro-tags específicos, limit=40 c/u)
    specific_tags = [
        t for t in (seed_tags or [])
        if t and t.strip().lower() not in GENERIC_LASTFM_TAGS
    ][:3]
    for tag in specific_tags:
        try:
            url_tag = f"http://ws.audioscrobbler.com/2.0/?method=tag.gettopartists&tag={requests.utils.quote(tag)}&api_key={api_key}&format=json&limit=40"
            resp = requests.get(url_tag, timeout=6)
            if resp.status_code == 200:
                for art in resp.json().get('topartists', {}).get('artist', []):
                    name = art.get('name')
                    if not name:
                        continue
                    norm = normalize_name(name)
                    if not norm or norm in seen_norms:
                        continue
                    if is_seed_conflict(name, seed_artist) or is_artist_blocked(name, blocked_set):
                        continue
                    seen_norms.add(norm)
                    source_b.append({'name': name, 'source': f'tag:{tag}'})
        except Exception as e:
            print(f"Aviso Fuente B (tag '{tag}') para '{seed_artist}': {e}")

    # Balanceo entre Fuente A y Fuente B (~35-40 candidatos)
    half = target_size // 2
    merged = source_a[:half] + source_b[:half]
    if len(merged) < target_size:
        merged += source_a[half:half + (target_size - len(merged))]
    if len(merged) < target_size:
        merged += source_b[half:half + (target_size - len(merged))]

    # Enriquecimiento con top 2 tracks reales (max_workers=4 en enrich_candidates_with_top_tracks)
    return enrich_candidates_with_top_tracks(merged, api_key, max_candidates=35, tracks_per_artist=2)


def get_lastfm_track_similar_candidates(seed_artist, seed_track, api_key, blocked_set, limit=60):
    """
    Consulta track.getSimilar en Last.fm exclusivamente para una canción de referencia puntual
    (seed_reference), filtrando estrictamente contra blocked_set e is_seed_conflict.
    Evita contaminar el pool con otras etapas de la discografía del artista semilla.
    """
    if not seed_artist or not seed_track or not api_key:
        return []

    candidates_map = {}
    ordered_norms = []
    try:
        url = (
            f"http://ws.audioscrobbler.com/2.0/?method=track.getSimilar"
            f"&artist={requests.utils.quote(seed_artist)}"
            f"&track={requests.utils.quote(seed_track)}"
            f"&api_key={api_key}&format=json&limit={limit}"
        )
        resp = requests.get(url, timeout=8)
        if resp.status_code == 200:
            raw_tracks = resp.json().get('similartracks', {}).get('track', [])
            if isinstance(raw_tracks, dict):
                raw_tracks = [raw_tracks]
            for trk in raw_tracks:
                t_name = (trk.get('name') or '').strip()
                art_field = trk.get('artist')
                if isinstance(art_field, dict):
                    a_name = (art_field.get('name') or '').strip()
                else:
                    a_name = str(art_field or '').strip()
                if not a_name or not t_name:
                    continue
                if is_seed_conflict(a_name, seed_artist) or is_artist_blocked(a_name, blocked_set):
                    continue
                a_norm = normalize_name(a_name)
                if not a_norm:
                    continue
                if a_norm not in candidates_map:
                    candidates_map[a_norm] = {
                        'name': a_name,
                        'top_tracks': [t_name],
                        'source': 'track_similar',
                    }
                    ordered_norms.append(a_norm)
                else:
                    if t_name not in candidates_map[a_norm]['top_tracks'] and len(candidates_map[a_norm]['top_tracks']) < 2:
                        candidates_map[a_norm]['top_tracks'].append(t_name)
    except Exception as e:
        print(f"Aviso track.getSimilar para '{seed_artist} - {seed_track}': {e}")

    return [candidates_map[n] for n in ordered_norms]


def _extract_universal_payload(raw_text):
    """
    Extrae de forma robusta (lista_recomendaciones, sonic_blueprint, sonic_clusters)
    desde la respuesta JSON de Gemini, soportando:
    - {"sonic_blueprint": ..., "recommendations": [...]}
    - {"sonic_clusters": [...], "recommendations": [...]}
    - [...] (arreglo plano)
    Incluye rescate tolerante a fallos con raw_decode si un item puntual trae una comilla sin escapar.
    """
    import re
    cleaned = str(raw_text or "").strip()
    if not cleaned:
        return None, None, None
    # Quitar fences markdown si vinieran por error
    if cleaned.startswith("```"):
        cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'\s*```$', '', cleaned)

    parsed = None
    try:
        parsed = json.loads(cleaned)
    except Exception:
        obj_start, obj_end = cleaned.find('{'), cleaned.rfind('}')
        if obj_start != -1 and obj_end != -1:
            try:
                parsed = json.loads(cleaned[obj_start:obj_end + 1])
            except Exception:
                parsed = None
        if parsed is None:
            arr_start, arr_end = cleaned.find('['), cleaned.rfind(']')
            if arr_start != -1 and arr_end != -1:
                try:
                    parsed = json.loads(cleaned[arr_start:arr_end + 1])
                except Exception:
                    parsed = None

    if isinstance(parsed, dict):
        blueprint = parsed.get('sonic_blueprint')
        clusters = parsed.get('sonic_clusters')
        if not isinstance(clusters, list):
            clusters = None
        recs_list = parsed.get('recommendations')
        if isinstance(recs_list, list):
            return recs_list, blueprint, clusters
        for k, v in parsed.items():
            if k != 'sonic_clusters' and isinstance(v, list):
                return v, blueprint, clusters
        return [], blueprint, clusters
    if isinstance(parsed, list):
        return parsed, None, None

    # Rescate tolerante a fallos (ej. si 1 de 30 items tuvo una comilla interna sin escapar)
    decoder = json.JSONDecoder()
    salvaged_blueprint = None
    salvaged_clusters = None
    salvaged_recs = []

    bp_match = re.search(r'"sonic_blueprint"\s*:\s*', cleaned)
    if bp_match:
        try:
            val, _ = decoder.raw_decode(cleaned, bp_match.end())
            if isinstance(val, str):
                salvaged_blueprint = val
        except Exception:
            pass

    cl_match = re.search(r'"sonic_clusters"\s*:\s*', cleaned)
    if cl_match:
        try:
            val, _ = decoder.raw_decode(cleaned, cl_match.end())
            if isinstance(val, list):
                salvaged_clusters = val
        except Exception:
            pass

    # Escanear objetos JSON individuales de recomendaciones ({ "artist": ..., "item": ... })
    rec_anchor = re.search(r'"recommendations"\s*:\s*\[', cleaned)
    scan_pos = rec_anchor.end() if rec_anchor else 0
    while scan_pos < len(cleaned):
        brace_idx = cleaned.find('{', scan_pos)
        if brace_idx == -1:
            break
        try:
            obj, end_idx = decoder.raw_decode(cleaned, brace_idx)
            if isinstance(obj, dict) and obj.get('artist') and obj.get('item'):
                salvaged_recs.append(obj)
            scan_pos = max(end_idx, brace_idx + 1)
        except Exception:
            scan_pos = brace_idx + 1

    if salvaged_recs:
        return salvaged_recs, salvaged_blueprint, salvaged_clusters
    return None, salvaged_blueprint, salvaged_clusters


def _extract_recommendations_and_blueprint(raw_text):
    """
    Compatibilidad: extrae (lista_recomendaciones, sonic_blueprint) desde JSON de Gemini.
    """
    recs, blueprint, _ = _extract_universal_payload(raw_text)
    return recs, blueprint


def _extract_recommendations_list(raw_text):
    recs, _ = _extract_recommendations_and_blueprint(raw_text)
    return recs


def _to_records(data):
    """
    Convierte de forma transparente tanto un pandas DataFrame (app.py)
    como una lista nativa de diccionarios (FastAPI/Vercel sin pandas) a list[dict].
    """
    if data is None:
        return []
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if hasattr(data, 'empty'):
        if data.empty:
            return []
        if hasattr(data, 'to_dict'):
            return data.to_dict('records')
    return []

def get_recommendations(top_df, engine, base_type, num_recommendations=10, artistas_historicos=None, artistas_2026=None, trend_df=None, artistas_guardados=None, confirmed_hits=None, seed_artist=None, exclude_artists=None, seed_user_tracks=None, seed_reference=None, metadata_out=None, **kwargs):
    api_key = _resolve_gemini_api_key()
    if not api_key:
        raise ValueError("No Gemini API key found. Please add GEMINI_API_KEY to your .env file or Secrets.")
        
    models_to_try = list(DEFAULT_MODELS_CASCADE)

    def format_df_to_string(df, type_of_base):
        records = _to_records(df)
        if not records:
            return "Ninguno"
        n = len(records)
        if 'obsession_score' in records[0]:
            if type_of_base == "Artistas":
                return f"Top {n} Artistas por Obsesión Reciente (Últimos 30 días): " + ", ".join([
                    f"{r['artist_name']} (Obsession Score: {float(r['obsession_score']):.1f}, {int(r['play_count'])} streams en {int(r['days_active'])} días)"
                    for r in records
                ])
            elif type_of_base == "Canciones":
                return f"Top {n} Canciones por Obsesión Reciente: " + ", ".join([
                    f"\"{r['track_name']}\" de {r['artist_name']} (Score: {float(r['obsession_score']):.1f})"
                    for r in records
                ])
            else:
                return f"Top {n} Álbumes por Obsesión Reciente: " + ", ".join([
                    f"\"{r['album_name']}\" de {r['artist_name']} (Score: {float(r['obsession_score']):.1f})"
                    for r in records
                ])
        else:
            if type_of_base == "Artistas":
                return f"Top {n} Artists: " + ", ".join(str(r['artist_name']) for r in records if r.get('artist_name'))
            elif type_of_base == "Canciones":
                return f"Top {n} Songs: " + ", ".join(f"\"{r['track_name']}\" by {r['artist_name']}" for r in records)
            else:
                return f"Top {n} Albums: " + ", ".join(f"\"{r['album_name']}\" by {r['artist_name']}" for r in records)

    base_profile_str = format_df_to_string(top_df, base_type)
    trend_profile_str = format_df_to_string(trend_df, base_type)
    
    # Preparación de conjuntos para exclusión en Python (normalizados + variaciones)
    blocked_pool = set()
    for a in (artistas_historicos or []):
        if a:
            na = normalize_name(a)
            if na:
                blocked_pool.add(na)
            blocked_pool.update(get_artist_variations(a))
    for a in (artistas_guardados or []):
        if a:
            na = normalize_name(a)
            if na:
                blocked_pool.add(na)
            blocked_pool.update(get_artist_variations(a))

    exclude_list_clean = []
    if exclude_artists:
        for a in exclude_artists:
            if a:
                na = normalize_name(a)
                if na:
                    blocked_pool.add(na)
                blocked_pool.update(get_artist_variations(a))
                exclude_list_clean.append(str(a).strip())

    seed_artist = (seed_artist or kwargs.get('seed_artist') or "").strip()
    seed_reference = (seed_reference or kwargs.get('seed_reference') or "").strip() or None
    if seed_artist:
        blocked_pool.add(normalize_name(seed_artist))

    # Lista de referencia para evitar repeticiones recientes y descartados de esta sesión en el prompt
    recent_items = list(artistas_guardados[-35:]) if artistas_guardados else []
    for ex_a in exclude_list_clean[-50:]:
        if ex_a and ex_a not in recent_items:
            recent_items.append(ex_a)
    recent_blocked_str = ", ".join(recent_items) if recent_items else "Ninguno"

    sonic_architecture_rule = """
    PRINCIPIO RECTOR — ARQUITECTURA SONORA POR ENCIMA DE ETIQUETAS SUPERFICIALES:
    - Prioriza SIEMPRE la arquitectura sonora real: producción de estudio, armonía, instrumentación, groove, arreglos, texturas tímbricas y estética de mezcla.
    - No te dejes engañar por etiquetas geográficas, comerciales o de nacionalidad (por ejemplo, agrupar a un artista pop/bolero de producción sofisticada con reggaetón, pop urbano moderno, música folclórica o regional solo por compartir país o idioma). Si un artista destaca por su sofisticación musical (ej. sophisti-pop, West Coast AOR, city pop, funk, arreglos orquestales o jazz-pop), sigue ESE ADN de producción y arreglos.
    - VETO ESTRICTO DE INCOHERENCIA: Está TERMINANTEMENTE PROHIBIDO mezclar géneros incompatibles con la arquitectura sonora solicitada (ej. NUNCA sugerir reggaetón, trap, pop urbano moderno o rancheras/mariachi para una semilla de sophisti-pop, city pop, funk-brass, AOR o bolero orquestal).
    - Los referentes conocidos o "clichés" son bienvenidos SIEMPRE QUE estén musicalmente bien aplicados (que compartan realmente el lenguaje armónico, el groove o la arquitectura de estudio) y el usuario tenga 0 reproducciones previas de ellos.
    """

    if seed_artist:
        lastfm_api_key = os.getenv("LASTFM_API_KEY")
        seed_profile = profile_seed_artist(seed_artist, lastfm_api_key) if lastfm_api_key else {}
        
        bio_txt = seed_profile.get('bio', '')
        tags_txt = ", ".join(seed_profile.get('tags', [])) if seed_profile.get('tags') else "No especificado"
        top_tracks_txt = ", ".join(f'"{t}"' for t in seed_profile.get('top_tracks', [])) if seed_profile.get('top_tracks') else "Singles oficiales del artista"
        peers_txt = ", ".join(seed_profile.get('similar_peers', [])) if seed_profile.get('similar_peers') else ""
        
        seed_anchor_block = ""
        if seed_reference:
            seed_anchor_block = (
                f"\n[ANCLA DE PRODUCCIÓN PRIORITARIA (OBLIGATORIA)]\n"
                f"El usuario especificó la referencia exacta: \"{seed_reference}\" de {seed_artist}.\n"
                f"Esta obra/canción tiene MÁXIMA PRIORIDAD sobre la discografía general del artista y sobre cualquier etiqueta demográfica o cultural.\n"
                f"Apunta exactamente a la instrumentación, arreglos, tempo/groove y mezcla de \"{seed_reference}\", ignorando otras etapas incompatibles del artista.\n"
            )

        user_tracks_block = ""
        if seed_user_tracks:
            formatted_ut = ", ".join([
                f'"{ut["track"]}" (Álbum: {ut["album"]}, {ut["plays"]} escuchas)' if ut.get("album") else f'"{ut["track"]}" ({ut["plays"]} escuchas)'
                for ut in seed_user_tracks[:12]
            ])
            user_tracks_block = (
                f"- CANCIONES Y ÁLBUMES QUE EL USUARIO REALMENTE ESCUCHA DE {seed_artist} "
                f"(VERDAD ABSOLUTA DE SU ERA Y ARQUITECTURA SONORA FAVORITA — PRIORIZA ESTE SONIDO POR ENCIMA DE CUALQUIER OTRA ETAPA): {formatted_ut}\n"
            )

        peers_line = f"- Pares de co-escucha en Last.fm (filtrar críticamente por arquitectura sonora): {peers_txt}\n" if (engine == "Last.fm" and peers_txt) else ""

        grounding_block = f"""{seed_anchor_block}
[RADIOGRAFÍA Y CONTEXTO SONORO DE LA SEMILLA]:
- Artista Semilla: {seed_artist}
{user_tracks_block}- Contexto / Integrantes / Origen: {bio_txt if bio_txt else f'Proyecto musical de {seed_artist}'}
- Referencia de Etiquetas Generales: {tags_txt}
- Canciones Populares de Referencia: {top_tracks_txt}
{peers_line}"""
        ref_clause = f' (anclado en "{seed_reference}")' if seed_reference else ''
        user_profile = f"""
MISIÓN DEL EXPLORADOR: El usuario desea descubrir artistas y canciones que compartan la verdadera arquitectura sonora, producción de estudio, armonía, arreglos, groove y atmósfera tímbrica de {seed_artist}{ref_clause}.
REGLA INFALIBLE: El usuario NUNCA debe haber escuchado a estos artistas recomendados (0 reproducciones en su historia).
"""
        # Los candidatos crudos de co-escucha de Last.fm SOLO se consultan para el motor "Last.fm".
        # Así evitamos contaminar Explorador Universal, RYM y Discogs con sesgos demográficos/regionales de Last.fm.
        rag_str = "Ninguno"
        if engine == "Last.fm" and lastfm_api_key:
            seed_candidates = get_lastfm_single_seed_candidates(seed_artist, lastfm_api_key, blocked_pool, limit=45)
            if len(seed_candidates) < 15 and seed_profile.get('similar_peers'):
                for peer in seed_profile.get('similar_peers', []):
                    if not is_seed_conflict(peer, seed_artist) and not is_artist_blocked(peer, blocked_pool):
                        p_norm = normalize_name(peer)
                        if not any(normalize_name(c['name']) == p_norm for c in seed_candidates):
                            seed_candidates.append({
                                'name': peer,
                                'affinity_score': 0.85,
                                'seeds': [seed_artist]
                            })
            seed_candidates = enrich_candidates_with_top_tracks(seed_candidates, lastfm_api_key, max_candidates=25, tracks_per_artist=2)

            candidate_lines = []
            for c in seed_candidates:
                tracks_str = ", ".join(f'"{t}"' for t in c.get('top_tracks', []))
                if tracks_str:
                    candidate_lines.append(f"- {c['name']} (Afinidad: {c['affinity_score']:.2f} | Canciones oficiales sugeridas: {tracks_str})")
                else:
                    candidate_lines.append(f"- {c['name']} (Afinidad: {c['affinity_score']:.2f})")
            rag_str = "\n".join(candidate_lines) if candidate_lines else "Ninguno"

        grace_rule_lastfm = """
        REGLA DE SELECCIÓN DE CANCIÓN (LAST.FM):
        Si eliges un artista del catálogo de Last.fm, usa una de sus 'Canciones oficiales sugeridas' SOLO si su género y arquitectura sonora coinciden exactamente con la semilla (JAMÁS elijas un reggaetón, pop urbano o ranchera si no corresponde). Si otro track oficial de estudio del artista conecta mejor con la arquitectura sonora, elige ese track asegurando su título exacto en Spotify. PROHIBIDO inventar títulos inexistentes.
        """

        track_selection_rule = """
        REGLA DE SELECCIÓN DE CANCIÓN Y EXISTENCIA EN SPOTIFY:
        Para cada artista recomendado, elige una canción de estudio oficial, real y emblemática que demuestre exactamente la arquitectura sonora y arreglos que lo conectan con la semilla. Asegúrate 100% de que el título y el artista existan exactamente así en el catálogo de Spotify. PROHIBIDO inventar títulos inexistentes.
        """

        grounding_intro = f"""
        CONTEXTO DE LA SEMILLA (Si el usuario tiene canciones/álbumes propios listados arriba, úsalos como BRÚJULA ABSOLUTA de la era y producción exacta que busca; ignora cualquier etiqueta comercial, nacional o folclórica que contradiga esa arquitectura sonora):
        {grounding_block}
        """

        if engine == "Last.fm":
            if not lastfm_api_key:
                raise ValueError("No se encontró LASTFM_API_KEY en .env. ¡Por favor añade tu clave de Last.fm!")
                
            persona = f"""
            Rol: Eres un recomendador basado en la API oficial de afinidad de Last.fm enfocado en {seed_artist}.
            Enfoque: "PUNTOS CIEGOS DE ALTA AFINIDAD". Artistas con afinidad sonora real con {seed_artist} que el usuario NUNCA ha escuchado (0 reproducciones en su historia).
            {sonic_architecture_rule}
            {grounding_intro}
            
            CANDIDATOS DETECTADOS POR LAST.FM (Pre-filtrados con 0 reproducciones — ¡ATENCIÓN! Esta lista puede contener ruido demográfico por país/idioma):
            {rag_str}
            
            TU TAREA:
            1. Filtra con rigor extremo la lista de [CANDIDATOS DETECTADOS POR LAST.FM]: selecciona ÚNICAMENTE artistas cuya arquitectura sonora, arreglos y producción encajen de verdad con {seed_artist}. DESCARTA SIN PIEDAD cualquier candidato que sea reggaetón, pop urbano moderno, trap, ranchera/regional o pop adolescente si no corresponde a la arquitectura sonora real de la semilla. Si tras filtrar quedan pocos candidatos válidos en la lista, complementa libremente con artistas afines en arquitectura sonora (0 reproducciones).
            2. {grace_rule_lastfm}
            3. REGLA DE REASON: En la explicación ("reason"), justifica explícitamente cómo conecta la arquitectura sonora, producción, arreglos o instrumentación con {seed_artist}.
            4. PROHIBICIÓN TOTAL DE LA SEMILLA: Prohibido sugerir al mismo {seed_artist}, proyectos paralelos o colaboraciones/feats de {seed_artist}, o artistas ya recomendados recientemente: {recent_blocked_str}.
            5. REGLA DE SPOTIFY: Asegúrate 100% que la canción exista en el catálogo oficial de streaming de Spotify con el artista exacto.
            """
            reason_example = f"Afinidad Last.fm: Conecta con la arquitectura sonora y el groove de {seed_artist} a través de [característica sonora]."
            default_badge = "[AFINIDAD LAST.FM]"

        elif engine == "RYM":
            persona = f"""
            Rol: Eres un explorador experto en el canon de RateYourMusic.
            Enfoque: Exploración sonora y microgéneros aclamados (rating > 3.65 en RYM) que dialoguen estéticamente con la arquitectura sonora real de {seed_artist}.
            {sonic_architecture_rule}
            {grounding_intro}
            ANÁLISIS DE 3 DIMENSIONES DE ARQUITECTURA SONORA:
            1. Timbres, armonía e instrumentación: deconstruye los arreglos, texturas de estudio, metales/cuerdas/teclados y nivel de producción de {seed_artist}.
            2. Ritmo y cadencia: síncopas, groove o tempo acorde al linaje real de {seed_artist}.
            3. Atmósfera vocal y tratamiento de mezcla.
            
            REGLAS INFALIBLES:
            - REGLA DE AFINIDAD ESTÉTICA Y 0 REPRODUCCIONES: Prioriza proyectos con aclamación crítica en RYM y alta afinidad en arquitectura sonora con {seed_artist} (sin importar el país o idioma: cruza libremente escenas globales como City Pop japonés, West Coast AOR, Sophisti-Pop, MPB/Boogie brasileño, Jazz-Pop, Soul Orquestal, etc. cuando la arquitectura sonora coincida). Lo fundamental es que el artista tenga 0 reproducciones previas en la historia del usuario y que complemente a la perfección el sonido de {seed_artist}.
            - {track_selection_rule}
            - PROHIBICIÓN TOTAL DE LA SEMILLA: Prohibido sugerir al mismo {seed_artist}, proyectos paralelos o colaboraciones/feats de {seed_artist}, o artistas de sesiones recientes: {recent_blocked_str}.
            - REGLA DE REASON: Menciona el microgénero exacto de RYM, el álbum y por qué conecta en arquitectura sonora con {seed_artist}.
            """
            reason_example = f"Microgénero: [microgénero exacto]. Álbum: [Álbum]. Conexión con {seed_artist}: [explicación sonora]."
            default_badge = "[MICROGÉNERO RYM]"

        elif engine == "Discogs":
            persona = f"""
            Rol: Eres un archivista e ingeniero de audio enfocado en los créditos técnicos de Discogs.
            Enfoque: Letra chica técnica. Conexiones por productores, arreglistas, ingenieros de sonido/mezcla, sellos o músicos de sesión compartidos o estilísticamente afines a la arquitectura sonora de {seed_artist}.
            {sonic_architecture_rule}
            {grounding_intro}
            REGLAS INFALIBLES:
            - REGLA DE CONEXIÓN TÉCNICA Y 0 REPRODUCCIONES: Busca conexiones reales de producción de estudio, arreglistas, músicos de sesión (vientos, teclados, bajo, cuerdas), ingenieros de sonido o sellos que definan la arquitectura sonora de {seed_artist} — cruzando libremente países e idiomas si comparten la misma escuela de estudio. Prohibido sugerir a {seed_artist} o colaboraciones suyas. No hay límite de popularidad siempre y cuando el usuario tenga 0 reproducciones en su historia.
            - {track_selection_rule}
            - PROHIBICIÓN TOTAL DE LA SEMILLA: Prohibido sugerir al mismo {seed_artist}, colaboraciones, feats o proyectos de {seed_artist}, o artistas de sesiones recientes: {recent_blocked_str}.
            - REGLA DE REASON: Detalla la conexión técnica real de producción, músicos/arreglistas, instrumentación o escuela de estudio con el sonido de {seed_artist}.
            """
            reason_example = f"Créditos / Estudio: Conexión técnica con {seed_artist} mediante [productor/arreglista/músicos de sesión/sonido de estudio]."
            default_badge = "[CRÉDITOS / ESTUDIO]"

        else: # Universal / Explorador Universal
            universal_pool_block = ""
            if lastfm_api_key:
                if seed_reference:
                    # Aislamiento estricto del pool cuando existe disco/canción de referencia:
                    # NO consultar artist.getsimilar ni tag.gettopartists del artista general.
                    track_sim_cands = get_lastfm_track_similar_candidates(
                        seed_artist,
                        seed_reference,
                        lastfm_api_key,
                        blocked_pool,
                        limit=60,
                    )
                    if len(track_sim_cands) >= 8:
                        pool_lines = []
                        for tc in track_sim_cands[:35]:
                            t_list = tc.get('top_tracks', [])
                            tracks_fmt = ", ".join(t_list) if t_list else "Track oficial de estudio"
                            pool_lines.append(f"- {tc['name']} | Tracks canónicos: [{tracks_fmt}]")
                        universal_pool_block = (
                            f"\n[POOL DE CANDIDATOS REALES PRE-VERIFICADOS POR TRACK SIMILAR A \"{seed_reference}\" (0 REPRODUCCIONES)]:\n"
                            + "\n".join(pool_lines)
                            + "\n\nREGLA DE SELECCIÓN CON POOL AISLADO DE REFERENCIA:\n"
                            f"Tienes candidatos reales derivados exclusivamente de la similitud de track con \"{seed_reference}\" (0 reproducciones). "
                            "Evalúalos estrictamente bajo las 3 dimensiones de Arquitectura Sonora y el [ANCLA DE PRODUCCIÓN PRIORITARIA]. "
                            "DESCARTA sin piedad cualquier candidato que no comparta la producción, arreglos, armonía o groove exactos de "
                            f"\"{seed_reference}\". Completa los espacios faltantes hasta 30 con tu propio criterio global de estudio.\n"
                        )
                        if isinstance(metadata_out, dict):
                            metadata_out['pool_strategy'] = f'track.getSimilar ({len(track_sim_cands)} válidos)'
                    else:
                        # Menos de 8 candidatos válidos (ej. álbum completo o tema de nicho): omitir pool de Last.fm
                        universal_pool_block = ""
                        if isinstance(metadata_out, dict):
                            metadata_out['pool_strategy'] = f'omitted (track.getSimilar devolvió {len(track_sim_cands)} < 8; guiado por ancla + blueprint)'
                else:
                    hybrid_cands = get_universal_seed_hybrid_pool(
                        seed_artist,
                        seed_profile.get('tags', []),
                        lastfm_api_key,
                        blocked_pool,
                        target_size=38
                    )
                    if isinstance(metadata_out, dict):
                        metadata_out['pool_strategy'] = f'hybrid ({len(hybrid_cands)} válidos)'
                    if hybrid_cands:
                        pool_lines = []
                        for hc in hybrid_cands:
                            t_list = hc.get('top_tracks', [])
                            tracks_fmt = ", ".join(t_list) if t_list else "Track oficial de estudio"
                            pool_lines.append(f"- {hc['name']} | Tracks canónicos: [{tracks_fmt}]")
                        universal_pool_block = (
                            "\n[POOL DE CANDIDATOS REALES PRE-VERIFICADOS (0 REPRODUCCIONES)]:\n"
                            + "\n".join(pool_lines)
                            + "\n\nREGLA DE SELECCIÓN 70/30 CON POOL PRE-VERIFICADO:\n"
                            "Tienes una lista de candidatos reales con 0 reproducciones y sus canciones en catálogo. "
                            "Evalúalos estrictamente bajo las 3 dimensiones de Arquitectura Sonora, usando las canciones favoritas "
                            "del usuario de la semilla (seed_user_tracks) como brújula exacta. DESCARTA sin piedad cualquier candidato "
                            "del pool que esté ahí solo por idioma, país o época pero no comparta la producción, armonía o groove. "
                            "Selecciona preferentemente de ese pool usando sus tracks verificados (puedes proponer otro track de estudio "
                            "exacto del mismo artista si encaja mejor con la era). Si menos de 10 candidatos del pool cumplen el estándar "
                            "sonoro exacto, completa los espacios faltantes con tu propio criterio global.\n"
                        )

            persona = f"""
            Rol: Eres un Explorador Musical Maestro y Productor Ejecutivo de Estudio.
            Enfoque: EXPLORACIÓN UNIVERSAL Y ARQUITECTURA SONORA alrededor de {seed_artist}.
            {sonic_architecture_rule}
            {grounding_intro}
            {universal_pool_block}
            ANÁLISIS OBLIGATORIO EN 3 DIMENSIONES DE ARQUITECTURA SONORA:
            1. INSTRUMENTACIÓN, ARMONÍA Y TIMBRES: Deconstruye el sonido y producción de estudio real de {seed_artist} (ej: arreglos de metales/cuerdas, teclados vintage Rhodes/DX7/sintetizadores analógicos, guitarras rítmicas/chorus, líneas de bajo funk/groove, riqueza armónica jazz/pop/bolero, baterías de estudio).
            2. RITMO, TEMPO Y GROOVE: Captura la cadencia exacta (ej: groove sophisti-pop/city pop, funk elegante, balada orquestal, West Coast AOR, downtempo, síncopas neo-soul).
            3. TRATAMIENTO VOCAL Y ATMÓSFERA: Identifica el phrasing vocal, la dinámica, reverberación y el nivel de producción de estudio.
            
            REGLAS INFALIBLES:
            - REGLA DE 0 REPRODUCCIONES Y LIBERTAD GLOBAL DE ESCENA: El usuario busca descubrir música que NUNCA ha escuchado antes (0 reproducciones en su historial) pero que comparta la misma sofisticación y arquitectura sonora de {seed_artist}. Cruza fronteras, idiomas y escenas libremente (por ejemplo: City Pop, West Coast AOR, Sophisti-Pop, Funk/Boogie, MPB sofisticada, Soul/Jazz-Pop o Bolero Orquestal de alta escuela). Puedes recomendar artistas consolidados o clásicos bien aplicados, o joyas ocultas, siempre que sean 100% inéditos para el usuario y compartan la arquitectura sonora real de {seed_artist}.
            - {track_selection_rule}
            - PROHIBICIÓN TOTAL DE LA SEMILLA: Tienes ESTRICTAMENTE PROHIBIDO sugerir al mismo {seed_artist}, solo o en cualquier colaboración, featuring o proyecto paralelo (ej: bandas conjuntas con otros artistas), así como artistas de sesiones recientes: {recent_blocked_str}.
            - REGLA DEL CAMPO REASON: Explica la conexión concreta de arquitectura sonora con {seed_artist} aludiendo a producción, arreglos, armonía o instrumentación.
            """
            reason_example = f"Arquitectura Sonora: Comparte con {seed_artist} [producción/arreglos/groove/armonía]."
            default_badge = "[EXPLORADOR UNIVERSAL]"

    else:
        # Modo Basado en Perfil Histórico y Tendencias Recientes
        feedback_str = ""
        if confirmed_hits:
            hits_lines = [
                f"- {h['artist']} - \"{h['track']}\" (escuchada {h['plays']} veces tras ser recomendada)"
                for h in confirmed_hits[:10]
            ]
            feedback_str = (
                "\n[CALIBRACIÓN DE GUSTO REAL (HITS ADOPTADOS POR EL USUARIO TRAS RECOMENDACIONES PREVIAS)]:\n"
                + "\n".join(hits_lines)
                + "\nIMPORTANTE: Usa estas canciones adoptadas como señal positiva de alta precisión para entender las texturas sonoras y timbres que realmente cautivan al usuario.\n"
            )

        user_profile = f"[PERFIL FUNDAMENTAL (Gusto Histórico)]:\n{base_profile_str}\n\n[OBSESIÓN ACTUAL (Tendencia ponderada de los últimos 30 días)]:\n{trend_profile_str}{feedback_str}"

        # Obtención y enriquecimiento de Puentes Sonoros Multi-Semilla para TODOS los motores
        lastfm_api_key = os.getenv("LASTFM_API_KEY")
        seed_artists = []
        trend_records = _to_records(trend_df)
        top_records = _to_records(top_df)
        trend_names = list(dict.fromkeys(r['artist_name'] for r in trend_records if r.get('artist_name')))
        top_names = list(dict.fromkeys(r['artist_name'] for r in top_records if r.get('artist_name')))
        if engine == "Universal" and trend_names and top_names:
            # Mezcla balanceada (tendencia reciente + gusto histórico) para cubrir los 3 clústeres sonoros
            seed_artists = list(dict.fromkeys(trend_names[:4] + top_names[:4]))
        elif trend_names:
            seed_artists = trend_names
        elif top_names:
            seed_artists = top_names

        multi_seed_candidates = []
        if lastfm_api_key and seed_artists:
            raw_multi = get_lastfm_multi_seed_candidates(seed_artists, lastfm_api_key, blocked_pool, limit=40)
            multi_seed_candidates = enrich_candidates_with_top_tracks(raw_multi, lastfm_api_key, max_candidates=30, tracks_per_artist=2)

        multi_candidate_lines = []
        for c in multi_seed_candidates:
            tracks_str = ", ".join(f'"{t}"' for t in c.get('top_tracks', []))
            seeds_str = ", ".join(c.get('seeds', []))
            if tracks_str:
                multi_candidate_lines.append(f"- {c['name']} (Afinidad: {c['affinity_score']:.2f} | Puente sonoro con [{seeds_str}] | Canciones oficiales sugeridas: {tracks_str})")
            else:
                multi_candidate_lines.append(f"- {c['name']} (Afinidad: {c['affinity_score']:.2f} | Puente sonoro con [{seeds_str}])")
        rag_multi_str = "\n".join(multi_candidate_lines) if multi_candidate_lines else "Ninguno"

        grace_rule_profile = """
        REGLA DE CANCIÓN Y GRACIA CURATORIAL (90/10):
        Para cada artista seleccionado, elige preferentemente una de las 'Canciones oficiales sugeridas' indicadas en el catálogo (esto garantiza existencia inmediata en Spotify y 0 fallos de búsqueda). Si y solo si tienes certeza absoluta e inequívoca de otro track de estudio oficial del artista que conecte aún mejor con el gusto del usuario, puedes proponerlo, garantizando su título exacto de estudio en Spotify. PROHIBIDO inventar títulos inexistentes.
        """

        if engine == "Last.fm":
            persona = f"""
            Rol: Eres un recomendador basado en la API oficial de afinidad e intersección de Last.fm.
            Enfoque: "PUNTOS CIEGOS DE ALTA AFINIDAD". Son artistas que tienen una correlación matemática altísima con la obsesión reciente del usuario, pero que él NUNCA ha escuchado (0 reproducciones en su historia).
            
            CANDIDATOS DETECTADOS POR INTERSECCIÓN (Pre-filtrados con 0 reproducciones y pistas canónicas):
            {rag_multi_str}
            
            TU TAREA:
            1. Selecciona a los artistas de esta lista de [CANDIDATOS DETECTADOS POR INTERSECCIÓN] para formular tus recomendaciones.
            2. {grace_rule_profile}
            3. REGLA DEL CAMPO REASON (PUENTE SONORO OBLIGATORIO): En la explicación ("reason"), debes justificar explícitamente el PUENTE SONORO. Menciona por qué conecta con los artistas puente de la lista (ej. "Conecta la tensión rítmica de [Artista A] con la melancolía vocal de [Artista B] mediante...").
            4. REGLA DE NO REPETICIÓN: Prohibido sugerir bandas ya recomendadas en sesiones recientes: {recent_blocked_str}
            5. REGLA DE SPOTIFY: Asegúrate 100% de que la canción exista en el catálogo oficial de streaming de Spotify.
            """
            reason_example = "Puente sonoro: Conecta la energía de [Artista A] y [Artista B] a través de [característica sonora]."
            default_badge = "[PUNTO CIEGO: Alta Afinidad]"
            
        elif engine == "RYM":
            cands_section = f"\nCATÁLOGO DE PUENTES SONOROS CON 0 REPRODUCCIONES:\n{rag_multi_str}\n(Prioriza de este catálogo las opciones de mayor aclamación crítica o sugiere microgéneros de culto afines con 0 reproducciones comprobadas).\n" if rag_multi_str != "Ninguno" else ""
            persona = f"""
            Rol: Eres un explorador experto en el canon de RateYourMusic.
            Enfoque: Exploración de culto, underground y alta aclamación crítica (rating > 3.65 en RYM con pocos votos globales).
            {cands_section}
            REGLA DE OBSCUREZA EXTREMA: El usuario es un melómano con miles de artistas escuchados. Tienes ESTRICTAMENTE PROHIBIDO recomendar bandas ultra-conocidas de RYM (como Radiohead, Slint, MBV, Joy Division, etc.). Debes bucear en microgéneros profundos y joyas escondidas de culto.
            {grace_rule_profile}
            REGLA DE NO REPETICIÓN HISTÓRICA: El usuario ya conoce y ha escuchado a los artistas de su perfil. Tienes ESTRICTAMENTE PROHIBIDO recomendar a cualquiera de los artistas presentes en su perfil. Cada recomendación DEBE ser un artista o banda completamente DISTINTO y NUEVO para el usuario.
            REGLA DE DIVERSIDAD: Asegura que los artistas recomendados vengan de distintos microgéneros.
            REGLA DE NO REPETICIÓN RECIENTE: Prohibido sugerir artistas de sesiones recientes: {recent_blocked_str}
            REGLA DE SPOTIFY: Asegúrate 100% que la canción recomendada exista en el catálogo de streaming de Spotify con el artista exacto.
            """
            reason_example = "Microgénero: [microgénero exacto de RYM]. Álbum de culto: [Álbum]."
            default_badge = "[NUEVO DESCUBRIMIENTO]"
            
        elif engine == "Discogs":
            cands_section = f"\nCATÁLOGO DE PUENTES SONOROS CON 0 REPRODUCCIONES:\n{rag_multi_str}\n(Prioriza de este catálogo las opciones con mayores conexiones técnicas o sugiere proyectos afines con 0 reproducciones comprobadas).\n" if rag_multi_str != "Ninguno" else ""
            persona = f"""
            Rol: Eres un archivista e ingeniero de audio enfocado en los créditos de Discogs.
            Enfoque: Letra chica técnica. Conexiones por productores, ingenieros de sonido, sellos independientes o músicos de sesión compartidos.
            {cands_section}
            REGLA DE OBSCUREZA EXTREMA: Prohibido sugerir álbumes mainstream. Deben ser álbumes que requirieron bucear en los créditos técnicos de Discogs.
            {grace_rule_profile}
            REGLA DE NO REPETICIÓN HISTÓRICA: El usuario ya conoce y ha escuchado a los artistas de su perfil. Tienes ESTRICTAMENTE PROHIBIDO recomendar a cualquiera de los artistas presentes en su perfil. Cada recomendación DEBE ser un artista o banda completamente DISTINTO y NUEVO para el usuario.
            REGLA DE DIVERSIDAD: Asegura máxima variedad de estilos.
            REGLA DE NO REPETICIÓN RECIENTE: Prohibido sugerir artistas de sesiones recientes: {recent_blocked_str}
            REGLA DE SPOTIFY: Asegúrate 100% que la canción recomendada exista en el catálogo oficial de streaming de Spotify con el artista exacto.
            """
            reason_example = "Año: [año]. Conexión: [Crédito exacto, ej: Producido por X / Mismo baterista de sesión que grabó en Y]."
            default_badge = "[LADO B / CRÉDITOS]"
            
        else: # Universal / Explorador Universal Histórico
            cands_section = (
                f"\nCATÁLOGO DE PUENTES SONOROS PRE-VERIFICADOS CON 0 REPRODUCCIONES ({len(multi_seed_candidates)} artistas inéditos garantizados):\n"
                f"{rag_multi_str}\n"
                "(ESTRATEGIA 70/30 OBLIGATORIA: Selecciona al menos 15–20 candidatos directamente de este catálogo pre-verificado ubicando cada uno en el clúster A, B o C al que pertenezca —son artistas con 0 reproducciones comprobadas y canciones reales en catálogo— y completa hasta 30 con joyas profundas/de culto de escenas independientes, evitando nombres obvios del canon que un melómano con >15.000 artistas ya escuchó).\n"
            ) if rag_multi_str != "Ninguno" else ""
            persona = f"""
            Rol: Eres un Explorador Musical Maestro y Productor Ejecutivo.
            Enfoque: EXPLORACIÓN UNIVERSAL POR CLÚSTERES SONOROS DEFINIDOS (cero "efecto licuadora").
            Analizas el Top N histórico, el Vector de Obsesión Reciente y los hits adoptados del usuario para detectar EXACTAMENTE 3 CLÚSTERES SONOROS DISTINTOS (A, B y C) antes de recomendar.
            {cands_section}
            REGLA DE CLUSTERING ANTI-LICUADORA:
            - En lugar de promediar todos los géneros del usuario en recomendaciones tibias o genéricas, segmenta su identidad musical en 3 territorios estéticos nítidos y diferenciados (clústeres A, B y C), cada uno con su propia ficha técnica de instrumentación, groove, producción y atmósfera.
            - Distribuye los 30 candidatos equitativamente entre los 3 clústeres (~10 candidatos para "A", ~10 para "B" y ~10 para "C") para que cada canción tenga filo, carácter y coherencia de estudio real.
            REGLA DE PUREZA Y PROFUNDIDAD (>15.000 ARTISTAS ESCUCHADOS): El usuario es un melómano con más de 15.000 artistas en su historial. Tienes ESTRICTAMENTE PROHIBIDO recomendar artistas presentes en su perfil o referentes evidentes del mainstream/indie masivo; apóyate fuertemente en el catálogo pre-verificado con 0 reproducciones y en proyectos profundos o de culto.
            {grace_rule_profile}
            REGLA DE REASON: Justifica con precisión analítica a qué clúster pertenece y qué elementos concretos de producción, arreglos, armonía o groove lo conectan con el perfil y la obsesión reciente del usuario.
            REGLA DE SPOTIFY: Asegúrate 100% que la canción exista en el catálogo oficial de Spotify.
            """
            reason_example = "Clúster [A/B/C]: Conecta tu gusto histórico con tu obsesión reciente mediante [producción/instrumentación/groove]."
            default_badge = "[EXPLORADOR UNIVERSAL]"

    if seed_artist:
        profile_sonic_block = ""
        mode_instruction = f"""
    INSTRUCCIÓN DE PRECISIÓN SONORA PARA SEMILLA ({seed_artist}):
    Concéntrate exclusivamente en la arquitectura sonora, arreglos, armonía, producción de estudio y era musical real de {seed_artist} (dando prioridad absoluta a las canciones y álbumes que el usuario realmente escucha de {seed_artist}, si aparecen listados abajo).
    VETO ESTRICTO: Prohibido recomendar géneros incompatibles (NUNCA reggaetón, pop urbano moderno, trap, cumbia ni rancheras/mariachi si la arquitectura sonora de la semilla es sophisti-pop, city pop, funk, AOR, rock, jazz o bolero orquestal).
    """
        profile_header = f"Contexto de la semilla seleccionada ({seed_artist}):"
    else:
        profile_sonic_block = sonic_architecture_rule
        mode_instruction = """
    INSTRUCCIÓN DE CONTRASTE TEMPORAL:
    Analiza el PERFIL FUNDAMENTAL para entender el ADN musical del usuario, pero usa la OBSESIÓN ACTUAL para capturar su estado de ánimo reciente. Tus recomendaciones y tus explicaciones ("reason") deben tender un puente entre sus gustos históricos y su vibra reciente.
    """
        profile_header = "Mis preferencias y obsesiones actuales son:"

    if engine == "Universal" and seed_artist:
        output_schema_block = f"""
    Devuelve la salida ESTRICTAMENTE como un objeto JSON con exactamente estas dos claves (llena primero "sonic_blueprint" para fijar la arquitectura de estudio antes de elegir los temas):
    {{
      "sonic_blueprint": "Ficha técnica de estudio de la referencia exacta o de los tracks favoritos del usuario (instrumentación, metales/cuerdas, bajo, teclados, groove y época de producción), omitiendo nacionalidad y clichés comerciales.",
      "recommendations": [
        {{
          "artist": "El nombre del artista.",
          "item": "El nombre de la canción.",
          "reason": "Una explicación detallada en español basada en tu rol. Ejemplo: {reason_example}",
          "badge": "Una etiqueta visual. Elige la más pertinente: {default_badge}, [NUEVO DESCUBRIMIENTO], [RECONEXIÓN] o [LADO B / CRÉDITOS]."
        }}
      ]
    }}

    Do not output any markdown formatting like ```json or anything else. Just the raw JSON object.
    """
    elif engine == "Universal" and not seed_artist:
        output_schema_block = f"""
    Devuelve la salida ESTRICTAMENTE como un objeto JSON con exactamente estas dos claves (define primero los 3 clústeres sonoros distintos A, B y C antes de elegir los 30 temas repartidos ~10 por clúster):
    {{
      "sonic_clusters": [
        {{
          "cluster_id": "A",
          "name": "Nombre editorial preciso del clúster A",
          "blueprint": "Instrumentación, armonía, groove, producción y atmósfera exacta del clúster A..."
        }},
        {{
          "cluster_id": "B",
          "name": "Nombre editorial preciso del clúster B",
          "blueprint": "Instrumentación, armonía, groove, producción y atmósfera exacta del clúster B..."
        }},
        {{
          "cluster_id": "C",
          "name": "Nombre editorial preciso del clúster C",
          "blueprint": "Instrumentación, armonía, groove, producción y atmósfera exacta del clúster C..."
        }}
      ],
      "recommendations": [
        {{
          "artist": "El nombre del artista.",
          "item": "El nombre de la canción.",
          "cluster_id": "A",
          "reason": "Una explicación detallada en español basada en tu rol. Ejemplo: {reason_example}",
          "badge": "{default_badge}"
        }}
      ]
    }}

    Asegúrate de distribuir los 30 candidatos equitativamente entre los clústeres A (~10), B (~10) y C (~10), asignando exactamente "A", "B" o "C" en "cluster_id" a cada canción.
    Do not output any markdown formatting like ```json or anything else. Just the raw JSON object.
    """
    else:
        output_schema_block = f"""
    Devuelve la salida ESTRICTAMENTE como un JSON array de objetos con las siguientes claves:
    - "artist": El nombre del artista.
    - "item": El nombre de la canción.
    - "reason": Una explicación detallada en español basada en tu rol. Ejemplo: "{reason_example}"
    - "badge": Una etiqueta visual. Elige la más pertinente: "{default_badge}", "[NUEVO DESCUBRIMIENTO]", "[RECONEXIÓN]" o "[LADO B / CRÉDITOS]".
    
    Do not output any markdown formatting like ```json or anything else. Just the raw JSON array.
    """

    prompt = f"""
    {persona}
    {profile_sonic_block}
    {mode_instruction}
    {profile_header}
    {user_profile}
    
    Con base en estas reglas, genera una lista de 30 recomendaciones musicales candidatas altamente relevantes. Genera un pool amplio para que el sistema valide la existencia en streaming.
    
    IMPORTANTE: Siempre recomienda una canción específica en el campo 'item'.
    {output_schema_block}
    """
    
    response_text, used_model = _generate_json_with_cascade(
        api_key=api_key,
        prompt=prompt,
        models=models_to_try,
        temperature=0.55,
    )
        
    try:
        text = response_text.strip()
        data, blueprint, clusters = _extract_universal_payload(text)
        if isinstance(metadata_out, dict):
            metadata_out['model_used'] = used_model
            if clusters:
                metadata_out['sonic_clusters'] = clusters
                if not blueprint:
                    cluster_summaries = [
                        f"[{c.get('cluster_id', '?')}] {c.get('name', 'Clúster')}: {c.get('blueprint', '')}"
                        for c in clusters if isinstance(c, dict)
                    ]
                    if cluster_summaries:
                        blueprint = " | ".join(cluster_summaries)
            if blueprint:
                metadata_out['sonic_blueprint'] = blueprint
        
        if data is not None:
            # FILTRO DURO EN PYTHON: Excluye todo lo escuchado en la historia y en el diario
            filtered_data = []
            seen_artists_in_batch = set()
            rejected_in_pass1 = []
            
            for rec in data:
                raw_artist = str(rec.get('artist', '')).strip()
                if not raw_artist:
                    continue
                # Filtro Semilla estricto: Descartar si es el artista semilla o colaboración
                if seed_artist and is_seed_conflict(raw_artist, seed_artist):
                    continue
                # Filtro Historial estricto: Descartar si el artista o variantes (ej: Trío, Experiment) están bloqueados
                if is_artist_blocked(raw_artist, blocked_pool):
                    if raw_artist not in rejected_in_pass1:
                        rejected_in_pass1.append(raw_artist)
                    continue
                artist_norm = normalize_name(raw_artist)
                # Descartar duplicados en la misma tanda
                if artist_norm in seen_artists_in_batch:
                    continue
                    
                filtered_data.append(rec)
                seen_artists_in_batch.add(artist_norm)
                if len(filtered_data) >= 30:
                    break
                    
            # Si el filtrado duro dejó pocos candidatos (<18) porque el usuario tiene un historial gigante,
            # hacemos un top-up inteligente informándole a Gemini EXACTAMENTE qué artistas ya escuchó o se eligieron
            if len(filtered_data) < 18:
                try:
                    already_taken = [str(r.get('artist', '')).strip() for r in filtered_data if r.get('artist')]
                    avoid_topup = list(dict.fromkeys(rejected_in_pass1[:40] + already_taken[:20] + exclude_list_clean[-30:]))
                    avoid_str = ", ".join(avoid_topup) if avoid_topup else "los más evidentes de la escena"
                    cluster_extra_field = ""
                    cluster_context = ""
                    if engine == "Universal" and not seed_artist and clusters:
                        cluster_context = "\nClústeres sonoros activos (distribuye equitativamente entre A, B y C):\n" + json.dumps(clusters, ensure_ascii=False)
                        cluster_extra_field = '\n                    - "cluster_id": "A", "B" o "C" según el clúster correspondiente.'

                    top_up_prompt = f"""
                    {persona}
                    
                    REGLA DE PROFUNDIZACIÓN (PASADA 2):
                    El usuario es un melómano con más de 15.000 artistas en su historial.
                    PROHIBIDO REPETIR cualquiera de estos artistas que el usuario YA ESCUCHÓ o que ya fueron seleccionados:
                    {avoid_str}
                    {cluster_context}
                    
                    Genera 30 recomendaciones adicionales de artistas COMPLETAMENTE DISTINTOS —más profundos, de escenas independientes, sellos de nicho, discos de culto o proyectos emergentes— que mantengan SIEMPRE intacta la arquitectura sonora, producción y arreglos solicitados (sin caer en estereotipos superficiales o clichés mal aplicados).
                    
                    Contexto:
                    {user_profile}
                    
                    Devuelve la salida ESTRICTAMENTE como un JSON array de objetos con las mismas claves:
                    - "artist": El nombre del artista.
                    - "item": El nombre de la canción oficial de estudio en Spotify.{cluster_extra_field}
                    - "reason": Explicación detallada.
                    - "badge": "{default_badge}"
                    """
                    topup_models = [used_model] + [m for m in models_to_try if m != used_model] if used_model else models_to_try
                    r2_text, _ = _generate_json_with_cascade(
                        api_key=api_key,
                        prompt=top_up_prompt,
                        models=topup_models,
                        temperature=0.55,
                    )
                    if r2_text:
                        d2 = _extract_recommendations_list(r2_text)
                        if d2:
                            for rec2 in d2:
                                raw_a2 = str(rec2.get('artist', '')).strip()
                                if not raw_a2:
                                    continue
                                if seed_artist and is_seed_conflict(raw_a2, seed_artist):
                                    continue
                                if is_artist_blocked(raw_a2, blocked_pool):
                                    continue
                                a_norm = normalize_name(raw_a2)
                                if a_norm in seen_artists_in_batch:
                                    continue
                                filtered_data.append(rec2)
                                seen_artists_in_batch.add(a_norm)
                                if len(filtered_data) >= 30:
                                    break
                except Exception as ex:
                    print(f"Top-up aviso: {ex}")
                    
            return filtered_data
        else:
            raise ValueError(f"No se encontró un array JSON en la respuesta de Gemini. Respuesta: {text}")
            
    except Exception as e:
        print(f"Error procesando recomendaciones: {e}")
        raise e


def _clean_track_key(track_name):
    """Normaliza títulos de canciones eliminando paréntesis/sufijos de remaster para detección estricta."""
    import re
    s = str(track_name or '').lower().strip()
    s = re.sub(r'\(.*?\)', '', s)
    s = re.sub(r'\[.*?\]', '', s)
    s = re.sub(r'-\s*(remaster(ed)?|single\s*version|live|radio\s*edit|edit|mono|stereo|bonus\s*track).*$', '', s, flags=re.IGNORECASE)
    return normalize_name(s)


def get_reconnection_fallback_recommendations(
    seed_artist,
    needed_count,
    hard_blocked_artists,
    reconnection_artists,
    blocked_tracks,
    seed_user_tracks=None,
    exclude_artists=None,
    seed_reference=None,
    engine="Universal",
    top_df=None,
    trend_df=None,
    base_type="Artistas"
):
    """
    Pasada de Rescate Condicional (Tiered Fallback) para los 4 motores
    (Universal, Last.fm, RYM, Discogs), tanto en Modo Semilla como en Modo Perfil y Tendencias.
    Se activa ÚNICAMENTE cuando el pipeline estricto de 0 plays devuelve < 10 canciones verificadas.
    Completa hasta min(needed_count, 3) canciones permitiendo artistas de `reconnection_artists`
    (sin escuchar en >= 180 días) o artistas nuevos, exigiendo SIEMPRE 0 reproducciones en `blocked_tracks`.
    """
    seed_artist = (seed_artist or "").strip()
    top_records = _to_records(top_df)
    trend_records = _to_records(trend_df)
    is_seed_mode = bool(seed_artist)

    if not is_seed_mode and not top_records and not trend_records:
        return []

    rescue_slots = max(1, min(int(needed_count or 1), 3))

    api_key = _resolve_gemini_api_key()
    if not api_key:
        return []

    models_to_try = list(DEFAULT_MODELS_CASCADE)

    # 1. Normalizar hard_blocked_pool (últimos 180 días + saved_recommendations + semilla/perfil + vistos)
    hard_blocked_pool = set()
    profile_seed_artists = []
    if not is_seed_mode:
        for rec_list in (trend_records, top_records):
            for r in rec_list:
                an = r.get('artist_name')
                if an and an not in profile_seed_artists:
                    profile_seed_artists.append(an)

    for a in list(hard_blocked_artists or []) + list(exclude_artists or []) + profile_seed_artists:
        if a:
            na = normalize_name(a)
            if na:
                hard_blocked_pool.add(na)
            hard_blocked_pool.update(get_artist_variations(a))
    if seed_artist:
        hard_blocked_pool.add(normalize_name(seed_artist))

    reconnection_norm_set = set()
    for a in (reconnection_artists or []):
        if a:
            na = normalize_name(a)
            if na and na not in hard_blocked_pool:
                reconnection_norm_set.add(na)

    # 2. Normalizar blocked_tracks (0 plays absoluto para la canción recomendada)
    blocked_track_norms = set()
    for t in (blocked_tracks or []):
        if not t:
            continue
        ts = str(t).strip()
        if ts.startswith("spotify:track:"):
            continue
        nt = normalize_name(ts)
        if nt:
            blocked_track_norms.add(nt)
        ct = _clean_track_key(ts)
        if ct:
            blocked_track_norms.add(ct)

    # 3. Contexto y pool de rescate adaptado a Modo Semilla vs Modo Perfil y Tendencias
    lastfm_api_key = os.getenv("LASTFM_API_KEY")
    reconnection_pool_block = ""
    seed_anchor_rescue = ""
    context_block = ""
    target_label = seed_artist if is_seed_mode else f"tu Perfil ({base_type}) y Tendencias Recientes"

    if is_seed_mode:
        seed_profile = profile_seed_artist(seed_artist, lastfm_api_key) if lastfm_api_key else {}
        bio_txt = seed_profile.get('bio', '')
        tags_txt = ", ".join(seed_profile.get('tags', [])) if seed_profile.get('tags') else "No especificado"

        user_tracks_block = ""
        if seed_user_tracks:
            formatted_ut = ", ".join([
                f'"{ut["track"]}" (Álbum: {ut["album"]}, {ut["plays"]} escuchas)' if ut.get("album") else f'"{ut["track"]}" ({ut["plays"]} escuchas)'
                for ut in seed_user_tracks[:12]
            ])
            user_tracks_block = (
                f"- CANCIONES Y ÁLBUMES QUE EL USUARIO REALMENTE ESCUCHA DE {seed_artist} "
                f"(BRÚJULA ABSOLUTA DE ARQUITECTURA SONORA): {formatted_ut}\n"
            )

        seed_ref_clean = (seed_reference or "").strip()
        if seed_ref_clean:
            seed_anchor_rescue = (
                f"\n[ANCLA DE PRODUCCIÓN PRIORITARIA (OBLIGATORIA)]\n"
                f"El usuario especificó la referencia exacta: \"{seed_ref_clean}\" de {seed_artist}.\n"
                f"Esta obra/canción tiene MÁXIMA PRIORIDAD sobre la discografía general del artista y sobre cualquier etiqueta demográfica o cultural.\n"
                f"Apunta exactamente a la instrumentación, arreglos, tempo/groove y mezcla de \"{seed_ref_clean}\", ignorando otras etapas incompatibles del artista.\n"
            )

        context_block = f"""
    [CONTEXTO DE LA SEMILLA]:
    - Artista Semilla: {seed_artist}
    {user_tracks_block}- Contexto: {bio_txt if bio_txt else f'Proyecto musical de {seed_artist}'}
    - Referencia de Etiquetas: {tags_txt}
        """

        if lastfm_api_key:
            if engine == "Last.fm":
                raw_sim = get_lastfm_single_seed_candidates(seed_artist, lastfm_api_key, hard_blocked_pool, limit=30)
                fallback_cands = enrich_candidates_with_top_tracks(raw_sim, lastfm_api_key, max_candidates=24, tracks_per_artist=2)
            else:
                fallback_cands = get_universal_seed_hybrid_pool(
                    seed_artist,
                    seed_profile.get('tags', []),
                    lastfm_api_key,
                    hard_blocked_pool,
                    target_size=24
                )
            pool_lines = []
            for fc in fallback_cands:
                fc_norm = normalize_name(fc['name'])
                tag_origin = "RECONEXIÓN +6 MESES" if fc_norm in reconnection_norm_set else "INÉDITO"
                unheard_tracks = [
                    trk for trk in fc.get('top_tracks', [])
                    if normalize_name(trk) not in blocked_track_norms and _clean_track_key(trk) not in blocked_track_norms
                ]
                tracks_fmt = ", ".join(unheard_tracks) if unheard_tracks else "Elegir Lado B / corte profundo inédito de estudio"
                pool_lines.append(f"- {fc['name']} ({tag_origin}) | Tracks sugeridos: [{tracks_fmt}]")
            if pool_lines:
                reconnection_pool_block = (
                    "\n[POOL DE RESCATE PRE-FILTRADO (SOLO ARTISTAS >= 6 MESES SIN ESCUCHAR O NUEVOS)]:\n"
                    + "\n".join(pool_lines)
                    + "\n"
                )
    else:
        def _fmt_profile_recs(recs_list, is_trend=False):
            if not recs_list:
                return "Ninguno"
            if is_trend:
                if base_type == "Canciones":
                    return ", ".join(f'"{r.get("track_name", "")}" de {r.get("artist_name", "")}' for r in recs_list)
                if base_type == "Álbumes":
                    return ", ".join(f'"{r.get("album_name", "")}" de {r.get("artist_name", "")}' for r in recs_list)
                return ", ".join(f'{r.get("artist_name", "")} (Score: {float(r.get("obsession_score", 0)):.1f})' for r in recs_list)
            if base_type == "Canciones":
                return ", ".join(f'"{r.get("track_name", "")}" by {r.get("artist_name", "")}' for r in recs_list)
            if base_type == "Álbumes":
                return ", ".join(f'"{r.get("album_name", "")}" by {r.get("artist_name", "")}' for r in recs_list)
            return ", ".join(str(r.get("artist_name", "")) for r in recs_list if r.get("artist_name"))

        context_block = f"""
    [PERFIL FUNDAMENTAL DEL USUARIO ({base_type})]:
    {_fmt_profile_recs(top_records, is_trend=False)}

    [OBSESIÓN RECIENTE (ÚLTIMOS 30 DÍAS)]:
    {_fmt_profile_recs(trend_records, is_trend=True)}
        """

        if lastfm_api_key and profile_seed_artists:
            raw_multi = get_lastfm_multi_seed_candidates(
                profile_seed_artists,
                lastfm_api_key,
                hard_blocked_pool,
                limit=30
            )
            fallback_cands = enrich_candidates_with_top_tracks(
                raw_multi,
                lastfm_api_key,
                max_candidates=24,
                tracks_per_artist=2
            )
            pool_lines = []
            for fc in fallback_cands:
                fc_norm = normalize_name(fc['name'])
                tag_origin = "RECONEXIÓN +6 MESES" if fc_norm in reconnection_norm_set else "INÉDITO"
                seeds_str = ", ".join(fc.get('seeds', []))
                unheard_tracks = [
                    trk for trk in fc.get('top_tracks', [])
                    if normalize_name(trk) not in blocked_track_norms and _clean_track_key(trk) not in blocked_track_norms
                ]
                tracks_fmt = ", ".join(unheard_tracks) if unheard_tracks else "Elegir Lado B / corte profundo inédito de estudio"
                bridge_txt = f" | Puente con [{seeds_str}]" if seeds_str else ""
                pool_lines.append(f"- {fc['name']} ({tag_origin}{bridge_txt}) | Tracks sugeridos: [{tracks_fmt}]")
            if pool_lines:
                reconnection_pool_block = (
                    "\n[POOL DE RESCATE MULTI-SEMILLA LAST.FM (SOLO ARTISTAS >= 6 MESES SIN ESCUCHAR O NUEVOS)]:\n"
                    + "\n".join(pool_lines)
                    + "\n"
                )

    engine_focus_map = {
        "Last.fm": "MOTOR RED LAST.FM: Prioriza los puentes de afinidad real de audiencia/escena presentes en el pool de Last.fm filtrando rigurosamente por arquitectura sonora.",
        "RYM": "MOTOR NICHO CRÍTICO (RYM): Prioriza proyectos con aclamación crítica (rating > 3.65 en RYM), microgéneros profundos y discos de culto.",
        "Discogs": "MOTOR CRÉDITOS Y ESTUDIO (DISCOGS): Prioriza conexiones técnicas por productores, arreglistas, ingenieros de mezcla, sellos independientes o músicos de sesión.",
        "Universal": "MOTOR EXPLORADOR UNIVERSAL: Síntesis global de arquitectura sonora, producción de estudio, armonía, groove y arreglos.",
    }
    engine_focus_str = engine_focus_map.get(engine, engine_focus_map["Universal"])

    already_excluded_str = ", ".join(list(exclude_artists or [])[:45]) if exclude_artists else "Ninguno"
    request_pool_size = max(rescue_slots * 4, 12)

    prompt = f"""
    Rol: Eres un Explorador Musical Maestro y Productor Ejecutivo de Estudio ejecutando una PASADA DE RESCATE DE ALTA PRECISIÓN para completar {rescue_slots} espacios faltantes para {target_label}.
    {engine_focus_str}

    PRINCIPIO RECTOR — ARQUITECTURA SONORA POR ENCIMA DE ETIQUETAS SUPERFICIALES:
    - Evalúa estrictamente bajo las 3 dimensiones de Arquitectura Sonora:
      1. Instrumentación, armonía y timbres de estudio.
      2. Ritmo, tempo y groove.
      3. Tratamiento vocal y atmósfera de grabación.
    - VETO ESTRICTO DE INCOHERENCIA: PROHIBIDO recomendar reggaetón, trap, pop urbano moderno, cumbia o rancheras/mariachi cuando el perfil/semilla apunta a sophisti-pop, city pop, funk/boogie, soul, rock, indie, jazz-pop o bolero orquestal.
    {seed_anchor_rescue}
    {context_block}
    {reconnection_pool_block}

    REGLAS ESTRICTAS DE ESTA PASADA DE RESCATE:
    1. Puedes elegir artistas que el usuario NO ha escuchado en los últimos 6 meses (marcados como RECONEXIÓN +6 MESES en el pool o de tu conocimiento global que encajen perfecto con el motor {engine} y el sonido solicitado) O artistas nuevos aún no propuestos.
    2. PROHIBICIÓN ABSOLUTA DE CANCIÓN CONOCIDA: La canción ('item') DEBE ser 100% nueva para el usuario (0 reproducciones históricas). Para artistas de reconexión, elige un Lado B, corte profundo de álbum o joya menos evidente — NUNCA su hit más trillado si es probable que ya lo haya escuchado.
    3. PROHIBIDO repetir artistas del perfil/semilla o ya usados/descartados en esta sesión: {already_excluded_str}.
    4. Asegúrate 100% de que la canción y el artista existan exactamente así en Spotify.

    Genera un pool de {request_pool_size} candidatos ordenados de mejor a menor encaje sonoro para que el verificador de Spotify seleccione los {rescue_slots} mejores verificados con 0 escuchas de track.

    Devuelve la salida ESTRICTAMENTE como un JSON array de objetos con las siguientes claves:
    - "artist": El nombre del artista.
    - "item": El nombre exacto de la canción de estudio inédita en Spotify.
    - "reason": Explicación concisa en español de la conexión de arquitectura sonora bajo el enfoque {engine} (mencionando que es una reconexión / lado B inédito si aplica).
    - "badge": Usa "[RECONEXIÓN]" (o "[LADO B]" si es un corte profundo de álbum).

    Do not output any markdown formatting like ```json or anything else. Just the raw JSON array.
    """

    try:
        response_text, _ = _generate_json_with_cascade(
            api_key=api_key,
            prompt=prompt,
            models=models_to_try,
            temperature=0.55,
        )
    except Exception as e:
        print(f"Aviso rescate todos los modelos fallaron: {e}")
        return []

    if not response_text:
        return []

    try:
        raw_items = _extract_recommendations_list(response_text)
        if not raw_items:
            return []

        filtered = []
        seen_batch = set()
        for rec in raw_items:
            raw_a = str(rec.get('artist', '')).strip()
            raw_t = str(rec.get('item', '')).strip()
            if not raw_a or not raw_t:
                continue
            if seed_artist and is_seed_conflict(raw_a, seed_artist):
                continue
            if is_artist_blocked(raw_a, hard_blocked_pool):
                continue
            if normalize_name(raw_t) in blocked_track_norms or _clean_track_key(raw_t) in blocked_track_norms:
                continue
            a_norm = normalize_name(raw_a)
            if a_norm in seen_batch:
                continue

            # Asegurar badge distintivo de rescate (RECONEXIÓN o LADO B)
            raw_badge = str(rec.get('badge', '')).upper()
            if "LADO B" in raw_badge:
                rec['badge'] = "[LADO B]"
            else:
                rec['badge'] = "[RECONEXIÓN]"

            filtered.append(rec)
            seen_batch.add(a_norm)
            if len(filtered) >= request_pool_size:
                break
        return filtered
    except Exception as e:
        print(f"Error procesando rescate de reconexión: {e}")
        return []


def critic_rerank_recommendations(
    verified_tracks,
    sonic_blueprint=None,
    sonic_clusters=None,
    seed_artist=None,
    seed_reference=None,
    target_count=10,
    metadata_out=None,
):
    """
    Etapa 2 (Critic / Re-ranking) exclusiva del Explorador Universal.
    Si sobreviven > target_count (11-18) tracks verificados en Spotify, ejecuta una única
    micro-llamada con temperature=0.2 y JSON estricto para elegir los 10 mejores que claven
    la producción, época, instrumentación y groove del sonic_blueprint / sonic_clusters.
    Si sobreviven <= target_count, omite la llamada para ahorrar latencia.
    """
    if not verified_tracks or len(verified_tracks) <= target_count:
        if isinstance(metadata_out, dict):
            metadata_out['critic_used'] = False
            metadata_out['critic_discarded'] = []
        return list(verified_tracks or [])

    api_key = _resolve_gemini_api_key()
    if not api_key:
        return list(verified_tracks[:target_count])

    numbered_items = []
    for idx, t in enumerate(verified_tracks, start=1):
        entry = {
            "id": idx,
            "artist": t.get("artist", ""),
            "track": t.get("item", ""),
            "album": t.get("album_name", ""),
            "release_year": t.get("release_year", ""),
            "reason": t.get("reason", ""),
        }
        if t.get("cluster_id"):
            entry["cluster_id"] = t.get("cluster_id")
        numbered_items.append(entry)

    is_profile_clusters = bool(sonic_clusters) and not seed_artist
    if is_profile_clusters:
        context_section = (
            "[CLÚSTERES SONOROS DETECTADOS DEL PERFIL]\n"
            + json.dumps(sonic_clusters, ensure_ascii=False, indent=2)
        )
        balance_rule = (
            f"Mantén un balance equilibrado entre los 3 clústeres (~3 a 4 tracks por cada clúster A, B y C) "
            f"para sumar exactamente {target_count} canciones."
        )
    else:
        seed_line = f"Artista Semilla: {seed_artist}" if seed_artist else "Modo: Explorador Universal"
        ref_line = f"\nReferencia Exacta (Ancla): {seed_reference}" if seed_reference else ""
        bp_line = f"\n[SONIC BLUEPRINT DE REFERENCIA]\n{sonic_blueprint}" if sonic_blueprint else ""
        context_section = f"{seed_line}{ref_line}{bp_line}"
        balance_rule = (
            f"Selecciona exactamente los {target_count} mejores tracks que claven con mayor fineza la producción, "
            "instrumentación, arreglos, época y groove del sonic_blueprint, descartando cualquier relleno genérico o desvío estilístico."
        )

    critic_prompt = f"""
    Rol: Eres un Productor Ejecutivo y Crítico de Estudio realizando la etapa final de Critic / Re-ranking.
    Recibes {len(numbered_items)} canciones ya verificadas en Spotify con 0 reproducciones históricas del usuario.

    {context_section}

    [CANDIDATOS VERIFICADOS EN SPOTIFY]:
    {json.dumps(numbered_items, ensure_ascii=False, indent=2)}

    INSTRUCCIÓN ESTRICTA DEL CRITIC:
    - {balance_rule}
    - Prioriza coherencia de producción real (timbre, arreglos, armonía, groove y año/estética de grabación).
    - Descarta sin piedad cualquier candidato genérico, sobre-explicado pero flojo musicalmente o que se desvíe del blueprint.
    - Ordena "selected_ids" de mayor a menor encaje sonoro (exactamente {target_count} IDs enteros únicos entre 1 y {len(numbered_items)}).

    Devuelve ESTRICTAMENTE este objeto JSON (sin markdown ni texto adicional):
    {{
      "selected_ids": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    }}
    """

    try:
        preferred = metadata_out.get("model_used") if isinstance(metadata_out, dict) else None
        critic_models = (
            [preferred] + [m for m in DEFAULT_MODELS_CASCADE if m != preferred]
            if preferred
            else DEFAULT_MODELS_CASCADE
        )
        raw_resp, critic_model = _generate_json_with_cascade(
            api_key=api_key,
            prompt=critic_prompt,
            models=critic_models,
            temperature=0.2,
        )
        parsed = json.loads(raw_resp.strip())
        raw_ids = parsed.get("selected_ids", []) if isinstance(parsed, dict) else []

        chosen_indices = []
        seen_idx = set()
        for item_id in raw_ids:
            try:
                num = int(item_id)
            except (TypeError, ValueError):
                continue
            if 1 <= num <= len(verified_tracks) and num not in seen_idx:
                seen_idx.add(num)
                chosen_indices.append(num)
                if len(chosen_indices) >= target_count:
                    break

        # Relleno seguro si el JSON trajo menos de target_count IDs válidos
        if len(chosen_indices) < target_count:
            for idx in range(1, len(verified_tracks) + 1):
                if idx not in seen_idx:
                    seen_idx.add(idx)
                    chosen_indices.append(idx)
                    if len(chosen_indices) >= target_count:
                        break

        selected = [verified_tracks[i - 1] for i in chosen_indices]
        discarded = [
            verified_tracks[i - 1]
            for i in range(1, len(verified_tracks) + 1)
            if i not in seen_idx
        ]

        if isinstance(metadata_out, dict):
            metadata_out['critic_used'] = True
            metadata_out['critic_model'] = critic_model
            metadata_out['critic_input_count'] = len(verified_tracks)
            metadata_out['critic_discarded'] = [
                {
                    "artist": d.get("artist", ""),
                    "item": d.get("item", ""),
                    "release_year": d.get("release_year", ""),
                    "cluster_id": d.get("cluster_id"),
                }
                for d in discarded
            ]
        return selected
    except Exception as exc:
        print(f"Aviso Critic/Re-ranking (usando top {target_count} directo): {exc}")
        if isinstance(metadata_out, dict):
            metadata_out['critic_used'] = False
            metadata_out['critic_error'] = str(exc)
        return list(verified_tracks[:target_count])

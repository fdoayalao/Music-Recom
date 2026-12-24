export type NavSection = "recommender" | "stats" | "diary";

export type RecommenderMode = "profile" | "seed";

export type MotorKey = "Universal" | "Last.fm" | "RYM" | "Discogs";

export type BaseType = "Artistas" | "Canciones" | "Álbumes";

export interface HealthResponse {
  status: string;
  supabase: {
    connected: boolean;
    error: string | null;
  };
  spotify: {
    connected: boolean;
    status: string;
  };
  runtime: {
    pandas_loaded: boolean;
    streamlit_loaded: boolean;
    timestamp_utc: string;
  };
}

export interface NowPlayingTrack {
  is_playing: boolean;
  is_recent?: boolean;
  track_name: string;
  artist_name: string;
  album_name?: string;
  cover_url?: string;
  url?: string;
}

export interface NowPlayingResponse {
  connected: boolean;
  now_playing: NowPlayingTrack | null;
}

export interface SyncResponse {
  status: string;
  fetched: number;
  inserted: number;
  skipped: number;
  synced_at_utc: string;
}

export interface StatsKPIs {
  total_hours: number;
  total_streams: number;
  unique_artists: number;
  unique_tracks: number;
}

export interface TopArtistRow {
  rank: number;
  artist: string;
  streams: number;
  hours_listened: number;
}

export interface TopSongRow {
  rank: number;
  song: string;
  artist: string;
  streams: number;
  hours_listened: number;
}

export interface TopAlbumRow {
  rank: number;
  album: string;
  artist: string;
  streams: number;
  hours_listened: number;
}

export interface StatsResponse {
  period: string;
  available_years: number[];
  kpis: StatsKPIs;
  top_artists: TopArtistRow[];
  top_songs: TopSongRow[];
  top_albums: TopAlbumRow[];
}

export interface ForgottenGem {
  rank: number;
  artist_name: string;
  track_name: string;
  total_plays: number;
  last_played: string;
  track_uri: string | null;
  spotify_url: string;
}

export interface ForgottenGemsResponse {
  period: string;
  total_gems: number;
  returned: number;
  gems: ForgottenGem[];
}

export interface RecommendationItem {
  artist: string;
  item: string;
  reason: string;
  badge?: string;
  cover_url?: string | null;
  spotify_url?: string;
  track_uri?: string;
  album_name?: string;
}

export interface RecommendPayload {
  mode: RecommenderMode;
  motor: MotorKey;
  period: string;
  base_type: BaseType;
  n_selection: number;
  seed_artist?: string | null;
  seed_reference?: string | null;
}

export interface RecommendResponse {
  count: number;
  mode: string;
  motor: string;
  period: string;
  seed_artist: string | null;
  seed_reference: string | null;
  sonic_blueprint: string | null;
  recommendations: RecommendationItem[];
}

export interface ExportPlaylistPayload {
  name: string;
  description: string;
  tracks: Array<{
    artist: string;
    item?: string;
    track?: string;
    track_uri?: string;
  }>;
  motor?: string | null;
}

export interface ExportPlaylistResponse {
  status: string;
  name: string;
  playlist_url: string;
}

export interface DiaryEntry {
  id: number;
  created_at: string | null;
  motor: string;
  artist_name: string;
  track_name: string;
  reason: string;
  badge: string;
  spotify_url: string | null;
  cover_url: string | null;
}

export interface DiaryResponse {
  motor_filter: string;
  available_motors: string[];
  count: number;
  entries: DiaryEntry[];
}

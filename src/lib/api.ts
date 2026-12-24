import type {
  DiaryResponse,
  ExportPlaylistPayload,
  ExportPlaylistResponse,
  ForgottenGemsResponse,
  HealthResponse,
  NowPlayingResponse,
  RecommendPayload,
  RecommendResponse,
  StatsResponse,
  SyncResponse,
} from "./types";

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body && typeof body.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // ignore parse errors
    }
    throw new Error(detail);
  }

  return res.json() as Promise<T>;
}

export function fetchHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/health", { cache: "no-store" });
}

export function fetchNowPlaying(): Promise<NowPlayingResponse> {
  return apiFetch<NowPlayingResponse>("/api/now-playing", { cache: "no-store" });
}

export function triggerLiveSync(): Promise<SyncResponse> {
  return apiFetch<SyncResponse>("/api/sync", { method: "POST" });
}

export function fetchStats(period: string): Promise<StatsResponse> {
  const q = encodeURIComponent(period || "All Time");
  return apiFetch<StatsResponse>(`/api/stats?period=${q}`, { cache: "no-store" });
}

export function fetchForgottenGems(period: string, limit = 500): Promise<ForgottenGemsResponse> {
  const q = encodeURIComponent(period || "All Time");
  return apiFetch<ForgottenGemsResponse>(`/api/forgotten-gems?period=${q}&limit=${limit}`, {
    cache: "no-store",
  });
}

export function generateRecommendations(payload: RecommendPayload): Promise<RecommendResponse> {
  return apiFetch<RecommendResponse>("/api/recommend", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function exportPlaylistToSpotify(
  payload: ExportPlaylistPayload
): Promise<ExportPlaylistResponse> {
  return apiFetch<ExportPlaylistResponse>("/api/export-playlist", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchDiary(motor = "Todos"): Promise<DiaryResponse> {
  const q = encodeURIComponent(motor || "Todos");
  return apiFetch<DiaryResponse>(`/api/diary?motor=${q}`, { cache: "no-store" });
}

export function formatIntCL(value: number): string {
  return Math.round(value).toLocaleString("es-CL");
}

export function formatDecimalCL(value: number): string {
  return value.toLocaleString("es-CL", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
}

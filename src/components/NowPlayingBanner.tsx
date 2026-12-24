"use client";

import React, { useEffect, useState } from "react";
import { Disc3 } from "lucide-react";
import { fetchNowPlaying } from "@/lib/api";
import type { NowPlayingTrack } from "@/lib/types";

export function NowPlayingBanner() {
  const [track, setTrack] = useState<NowPlayingTrack | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let active = true;

    const load = async () => {
      try {
        const res = await fetchNowPlaying();
        if (active) {
          setTrack(res.now_playing);
        }
      } catch {
        // fail silently to avoid noisy UI if offline/disconnected
      } finally {
        if (active) setLoaded(true);
      }
    };

    load();
    const interval = setInterval(load, 30000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, []);

  if (!loaded || !track) {
    return null;
  }

  const isPlaying = Boolean(track.is_playing);
  const accentColor = isPlaying ? "#1DB954" : "#38bdf8";
  const badgeText = isPlaying ? "Escuchando Ahora" : "Última Reproducción";
  const borderColor = isPlaying
    ? "rgba(29, 185, 84, 0.38)"
    : "rgba(56, 189, 248, 0.3)";
  const bgGradient = isPlaying
    ? "linear-gradient(90deg, rgba(29, 185, 84, 0.14) 0%, rgba(56, 189, 248, 0.06) 100%)"
    : "linear-gradient(90deg, rgba(56, 189, 248, 0.12) 0%, rgba(192, 132, 252, 0.08) 100%)";

  return (
    <a
      href={track.url || "#"}
      target="_blank"
      rel="noopener noreferrer"
      className="group mb-6 block rounded-2xl px-4 py-3 backdrop-blur-md transition-all hover:brightness-110 sm:px-5"
      style={{
        background: bgGradient,
        border: `1px solid ${borderColor}`,
        boxShadow: "0 4px 18px rgba(0, 0, 0, 0.22)",
      }}
    >
      <div className="flex items-center justify-between gap-4">
        <div className="flex min-w-0 items-center gap-3.5">
          {track.cover_url ? (
            <img
              src={track.cover_url}
              alt={track.track_name}
              className={`h-13 w-13 h-[52px] w-[52px] flex-shrink-0 rounded-full object-cover ${
                isPlaying ? "animate-vinyl-spin" : ""
              }`}
              style={{ border: `2px solid ${accentColor}` }}
            />
          ) : (
            <div
              className={`flex h-[52px] w-[52px] flex-shrink-0 items-center justify-center rounded-full bg-white/[0.06] ${
                isPlaying ? "animate-vinyl-spin" : ""
              }`}
              style={{ border: `2px solid ${accentColor}`, color: accentColor }}
            >
              <Disc3 className="h-6 w-6" />
            </div>
          )}

          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span
                className="inline-block h-2 w-2 flex-shrink-0 rounded-full"
                style={{
                  backgroundColor: accentColor,
                  boxShadow: `0 0 8px ${accentColor}`,
                }}
              />
              <span
                className="text-[11px] font-extrabold uppercase tracking-[0.12em]"
                style={{ color: accentColor }}
              >
                {badgeText}
              </span>
            </div>
            <div className="mt-0.5 truncate text-base font-bold text-white sm:text-lg">
              {track.track_name}
            </div>
            <div className="truncate text-xs text-zinc-400 sm:text-sm">
              {track.artist_name}
              {track.album_name ? ` · ${track.album_name}` : ""}
            </div>
          </div>
        </div>

        <div
          className="hidden flex-shrink-0 items-center gap-1.5 text-xs font-semibold sm:flex"
          style={{ color: accentColor }}
        >
          <span>Abrir en Spotify</span>
          <span className="text-base transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5">
            ↗
          </span>
        </div>
      </div>
    </a>
  );
}

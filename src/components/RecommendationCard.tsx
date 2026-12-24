"use client";

import React from "react";
import { Disc3 } from "lucide-react";

interface RecommendationCardProps {
  artist: string;
  track: string;
  reason: string;
  badge?: string | null;
  coverUrl?: string | null;
  spotifyUrl?: string | null;
  pillText: string;
  indexNumber?: number;
  dateText?: string | null;
}

function getBadgeStyle(cleanBadge: string): { color: string; bg: string; border: string } {
  if (cleanBadge.includes("RECONEXIÓN") || cleanBadge.includes("RECONEXION")) {
    return {
      color: "#c084fc",
      bg: "rgba(192, 132, 252, 0.12)",
      border: "rgba(192, 132, 252, 0.35)",
    };
  }
  if (cleanBadge.includes("LADO B")) {
    return {
      color: "#f59e0b",
      bg: "rgba(245, 158, 11, 0.12)",
      border: "rgba(245, 158, 11, 0.35)",
    };
  }
  if (cleanBadge.includes("PUNTO CIEGO")) {
    return {
      color: "#10b981",
      bg: "rgba(16, 185, 129, 0.12)",
      border: "rgba(16, 185, 129, 0.35)",
    };
  }
  if (
    cleanBadge.includes("EXPLORADOR") ||
    cleanBadge.includes("UNIVERSAL") ||
    cleanBadge.includes("CURADUR")
  ) {
    return {
      color: "#ec4899",
      bg: "rgba(236, 72, 153, 0.12)",
      border: "rgba(236, 72, 153, 0.35)",
    };
  }
  return {
    color: "#38bdf8",
    bg: "rgba(56, 189, 248, 0.12)",
    border: "rgba(56, 189, 248, 0.35)",
  };
}

export function RecommendationCard({
  artist,
  track,
  reason,
  badge,
  coverUrl,
  spotifyUrl,
  pillText,
  indexNumber,
  dateText,
}: RecommendationCardProps) {
  const cleanBadge = badge
    ? badge.replace(/[^\p{L}\p{N}\s/-]/gu, "").trim().toUpperCase()
    : "";
  const badgeStyle = cleanBadge ? getBadgeStyle(cleanBadge) : null;

  return (
    <article className="rec-card">
      {/* Top-right index [01]...[10] OR date/time for Diary */}
      {typeof indexNumber === "number" ? (
        <span className="pointer-events-none absolute right-5 top-4 select-none font-mono text-lg font-extrabold tracking-tight text-white/25 sm:text-xl">
          [{String(indexNumber).padStart(2, "0")}]
        </span>
      ) : dateText ? (
        <span className="absolute right-5 top-4 text-xs font-medium text-zinc-500">
          {dateText}
        </span>
      ) : null}

      {cleanBadge && badgeStyle && (
        <div
          className="mb-2.5 inline-block rounded px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.12em]"
          style={{
            color: badgeStyle.color,
            backgroundColor: badgeStyle.bg,
            border: `1px solid ${badgeStyle.border}`,
          }}
        >
          {cleanBadge}
        </div>
      )}

      {/* Cover 56x56 + Title & Artist */}
      <div className="flex items-center gap-3.5 pr-12">
        {coverUrl ? (
          <img
            src={coverUrl}
            alt={`${track} — ${artist}`}
            className="h-14 w-14 flex-shrink-0 rounded-lg object-cover shadow-md shadow-black/50"
          />
        ) : (
          <div className="flex h-14 w-14 flex-shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/[0.04] text-zinc-500">
            <Disc3 className="h-6 w-6" />
          </div>
        )}

        <div className="min-w-0 flex-1">
          {spotifyUrl ? (
            <a
              href={spotifyUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="group inline-flex items-baseline gap-1.5 text-lg font-bold leading-snug text-white transition-colors hover:text-sky-400"
            >
              <span className="truncate">{track}</span>
              <span className="flex-shrink-0 text-sm text-sky-400 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5">
                ↗
              </span>
            </a>
          ) : (
            <h4 className="truncate text-lg font-bold leading-snug text-white">
              {track}
            </h4>
          )}
          <p className="mt-0.5 truncate text-sm font-medium text-zinc-400">
            {artist}
          </p>
        </div>
      </div>

      {/* Motor / Seed pill */}
      <div className="mt-3.5 mb-2.5 inline-block rounded-full bg-sky-400/[0.08] px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-sky-400">
        {pillText}
      </div>

      {/* Curatorial / Sonic Architecture justification */}
      {reason && <p className="rec-reason">{reason}</p>}
    </article>
  );
}

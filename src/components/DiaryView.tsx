"use client";

import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { fetchDiary } from "@/lib/api";
import type { DiaryResponse } from "@/lib/types";
import { RecommendationCard } from "./RecommendationCard";

const DEFAULT_MOTORS = ["Todos", "Universal", "Last.fm", "RYM", "Discogs"];

export function DiaryView() {
  const [motorFilter, setMotorFilter] = useState("Todos");
  const [diary, setDiary] = useState<DiaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await fetchDiary(motorFilter);
        if (active) setDiary(res);
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Error cargando el diario");
        }
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => {
      active = false;
    };
  }, [motorFilter]);

  const motorOptions = diary?.available_motors?.length
    ? diary.available_motors
    : DEFAULT_MOTORS;

  return (
    <section className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
            Diario de Descubrimientos
          </h2>
          <p className="mt-1 text-sm text-zinc-400">
            Registro histórico de todas las recomendaciones verificadas y guardadas.
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {motorOptions.map((m) => {
            const active = motorFilter === m;
            return (
              <button
                key={m}
                type="button"
                onClick={() => setMotorFilter(m)}
                className={`rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-all ${
                  active
                    ? "border-sky-400/50 bg-sky-400/15 text-sky-300"
                    : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:border-white/20 hover:text-zinc-200"
                }`}
              >
                {m}
              </button>
            );
          })}
        </div>
      </div>

      {loading && (
        <div className="glass-surface flex items-center justify-center gap-3 p-12 text-sm text-zinc-400">
          <Loader2 className="h-5 w-5 animate-spin text-sky-400" />
          <span>Cargando diario...</span>
        </div>
      )}

      {error && (
        <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-200">
          Error cargando el diario: {error}
        </div>
      )}

      {!loading && !error && diary && diary.entries.length === 0 && (
        <div className="glass-surface p-10 text-center text-sm text-zinc-400">
          No hay recomendaciones registradas para este filtro todavía.
        </div>
      )}

      {!loading && !error && diary && diary.entries.length > 0 && (
        <div className="space-y-4">
          {diary.entries.map((entry) => (
            <RecommendationCard
              key={entry.id}
              artist={entry.artist_name}
              track={entry.track_name}
              reason={entry.reason}
              badge={entry.badge}
              coverUrl={entry.cover_url}
              spotifyUrl={entry.spotify_url}
              pillText={`/ MOTOR: ${entry.motor} /`}
              dateText={entry.created_at}
            />
          ))}
        </div>
      )}
    </section>
  );
}

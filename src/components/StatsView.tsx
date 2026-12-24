"use client";

import React, { useMemo, useState } from "react";
import { Loader2, Search } from "lucide-react";
import { formatDecimalCL, formatIntCL } from "@/lib/api";
import type { StatsResponse } from "@/lib/types";

interface StatsViewProps {
  stats: StatsResponse | null;
  loading: boolean;
  error: string | null;
  selectedPeriod: string;
}

type StatsTab = "artists" | "songs" | "albums";

export function StatsView({
  stats,
  loading,
  error,
  selectedPeriod,
}: StatsViewProps) {
  const [activeTab, setActiveTab] = useState<StatsTab>("artists");
  const [searchQuery, setSearchQuery] = useState("");

  const q = searchQuery.trim().toLowerCase();

  const filteredArtists = useMemo(() => {
    if (!stats) return [];
    if (!q) return stats.top_artists;
    return stats.top_artists.filter((r) => r.artist.toLowerCase().includes(q));
  }, [stats, q]);

  const filteredSongs = useMemo(() => {
    if (!stats) return [];
    if (!q) return stats.top_songs;
    return stats.top_songs.filter(
      (r) =>
        r.song.toLowerCase().includes(q) || r.artist.toLowerCase().includes(q)
    );
  }, [stats, q]);

  const filteredAlbums = useMemo(() => {
    if (!stats) return [];
    if (!q) return stats.top_albums;
    return stats.top_albums.filter(
      (r) =>
        r.album.toLowerCase().includes(q) || r.artist.toLowerCase().includes(q)
    );
  }, [stats, q]);

  if (loading && !stats) {
    return (
      <div className="glass-surface flex items-center justify-center gap-3 p-12 text-sm text-zinc-400">
        <Loader2 className="h-5 w-5 animate-spin text-sky-400" />
        <span>Cargando estadísticas de {selectedPeriod}...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-200">
        Error cargando estadísticas: {error}
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="glass-surface p-8 text-center text-sm text-zinc-400">
        Sin datos disponibles para el período {selectedPeriod}.
      </div>
    );
  }

  const kpis = [
    { label: "Horas Totales", value: formatIntCL(stats.kpis.total_hours) },
    { label: "Streams", value: formatIntCL(stats.kpis.total_streams) },
    { label: "Artistas", value: formatIntCL(stats.kpis.unique_artists) },
    { label: "Canciones", value: formatIntCL(stats.kpis.unique_tracks) },
  ];

  const tabs: Array<{ id: StatsTab; label: string }> = [
    { id: "artists", label: "Top Artistas" },
    { id: "songs", label: "Top Canciones" },
    { id: "albums", label: "Top Álbumes" },
  ];

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
          Resumen: {stats.period}
        </h2>
        {loading && (
          <span className="inline-flex items-center gap-1.5 text-xs text-zinc-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-400" />
            Actualizando...
          </span>
        )}
      </div>

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {kpis.map((kpi) => (
          <div key={kpi.label} className="glass-surface p-5 text-center">
            <div className="text-gradient text-3xl font-extrabold tracking-tight sm:text-4xl">
              {kpi.value}
            </div>
            <div className="mt-2 text-xs font-semibold uppercase tracking-[0.12em] text-zinc-400">
              {kpi.label}
            </div>
          </div>
        ))}
      </div>

      {/* Rankings header + tabs + client search */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="inline-flex rounded-xl border border-white/[0.08] bg-white/[0.02] p-1">
          {tabs.map((tab) => {
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`rounded-lg px-4 py-2 text-xs font-bold transition-all sm:text-sm ${
                  active
                    ? "bg-white/[0.08] text-white shadow-sm"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <span className={active ? "text-gradient" : ""}>{tab.label}</span>
              </button>
            );
          })}
        </div>

        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filtrar en el Top 50..."
            className="w-full rounded-xl border border-white/[0.08] bg-white/[0.03] py-2 pl-10 pr-3.5 text-sm text-zinc-100 placeholder:text-zinc-500 outline-none transition-colors focus:border-sky-400"
          />
        </div>
      </div>

      {/* Glassmorphism Table */}
      <div className="glass-surface overflow-x-auto">
        {activeTab === "artists" && (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-white/[0.08] bg-white/[0.04] text-[11px] font-bold uppercase tracking-[0.1em] text-zinc-400">
                <th className="px-5 py-3.5 w-14">#</th>
                <th className="px-5 py-3.5">Artista</th>
                <th className="px-5 py-3.5 text-right">Streams</th>
                <th className="px-5 py-3.5 text-right">Horas</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.03] text-sm">
              {filteredArtists.map((row) => (
                <tr
                  key={`${row.rank}-${row.artist}`}
                  className="transition-colors hover:bg-white/[0.04]"
                >
                  <td className="px-5 py-3.5 font-mono font-bold text-sky-400">
                    {row.rank}
                  </td>
                  <td className="px-5 py-3.5 font-semibold text-zinc-100">
                    {row.artist}
                  </td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-300">
                    {formatIntCL(row.streams)}
                  </td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-400">
                    {formatDecimalCL(row.hours_listened)}
                  </td>
                </tr>
              ))}
              {filteredArtists.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-5 py-8 text-center text-zinc-500">
                    Sin coincidencias para &ldquo;{searchQuery}&rdquo;.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}

        {activeTab === "songs" && (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-white/[0.08] bg-white/[0.04] text-[11px] font-bold uppercase tracking-[0.1em] text-zinc-400">
                <th className="px-5 py-3.5 w-14">#</th>
                <th className="px-5 py-3.5">Canción</th>
                <th className="px-5 py-3.5">Artista</th>
                <th className="px-5 py-3.5 text-right">Streams</th>
                <th className="px-5 py-3.5 text-right">Horas</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.03] text-sm">
              {filteredSongs.map((row) => (
                <tr
                  key={`${row.rank}-${row.song}-${row.artist}`}
                  className="transition-colors hover:bg-white/[0.04]"
                >
                  <td className="px-5 py-3.5 font-mono font-bold text-sky-400">
                    {row.rank}
                  </td>
                  <td className="px-5 py-3.5 font-semibold text-zinc-100">
                    {row.song}
                  </td>
                  <td className="px-5 py-3.5 text-zinc-400">{row.artist}</td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-300">
                    {formatIntCL(row.streams)}
                  </td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-400">
                    {formatDecimalCL(row.hours_listened)}
                  </td>
                </tr>
              ))}
              {filteredSongs.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center text-zinc-500">
                    Sin coincidencias para &ldquo;{searchQuery}&rdquo;.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}

        {activeTab === "albums" && (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-white/[0.08] bg-white/[0.04] text-[11px] font-bold uppercase tracking-[0.1em] text-zinc-400">
                <th className="px-5 py-3.5 w-14">#</th>
                <th className="px-5 py-3.5">Álbum</th>
                <th className="px-5 py-3.5">Artista</th>
                <th className="px-5 py-3.5 text-right">Streams</th>
                <th className="px-5 py-3.5 text-right">Horas</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.03] text-sm">
              {filteredAlbums.map((row) => (
                <tr
                  key={`${row.rank}-${row.album}-${row.artist}`}
                  className="transition-colors hover:bg-white/[0.04]"
                >
                  <td className="px-5 py-3.5 font-mono font-bold text-sky-400">
                    {row.rank}
                  </td>
                  <td className="px-5 py-3.5 font-semibold text-zinc-100">
                    {row.album}
                  </td>
                  <td className="px-5 py-3.5 text-zinc-400">{row.artist}</td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-300">
                    {formatIntCL(row.streams)}
                  </td>
                  <td className="px-5 py-3.5 text-right tabular-nums text-zinc-400">
                    {formatDecimalCL(row.hours_listened)}
                  </td>
                </tr>
              ))}
              {filteredAlbums.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center text-zinc-500">
                    Sin coincidencias para &ldquo;{searchQuery}&rdquo;.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

"use client";

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Info,
  ListPlus,
  Loader2,
  Shuffle,
  SlidersHorizontal,
} from "lucide-react";
import {
  exportPlaylistToSpotify,
  fetchForgottenGems,
  formatIntCL,
  generateRecommendations,
} from "@/lib/api";
import type {
  BaseType,
  ForgottenGem,
  ForgottenGemsResponse,
  MotorKey,
  RecommenderMode,
  RecommendResponse,
} from "@/lib/types";
import { RecommendationCard } from "./RecommendationCard";

interface RecommenderViewProps {
  selectedPeriod: string;
}

type SubTab = "gems" | "recommender";

const MOTOR_OPTIONS: Array<{
  key: MotorKey;
  label: string;
  description: string;
}> = [
  {
    key: "Universal",
    label: "Explorador Universal",
    description:
      "Análisis de arquitectura sonora integral (instrumentación, armonía, groove y producción), combinando pool híbrido 70/30 y ancla opcional.",
  },
  {
    key: "Last.fm",
    label: "Red Last.fm",
    description:
      "Conexiones de audiencia y escena musical mediante la API oficial de Last.fm filtradas contra tu historial.",
  },
  {
    key: "RYM",
    label: "Nicho Crítico (RYM)",
    description:
      "Microgéneros aclamados y joyas de culto del canon crítico de RateYourMusic.",
  },
  {
    key: "Discogs",
    label: "Créditos y Estudio (Discogs)",
    description:
      "Conexiones técnicas por productores, arreglistas, ingenieros de sonido, músicos de sesión y sellos.",
  },
];

export function RecommenderView({ selectedPeriod }: RecommenderViewProps) {
  const [subTab, setSubTab] = useState<SubTab>("recommender");

  // --- Gemas de Catálogo state ---
  const [gemsData, setGemsData] = useState<ForgottenGemsResponse | null>(null);
  const [gemsLoading, setGemsLoading] = useState(false);
  const [gemsError, setGemsError] = useState<string | null>(null);
  const [randomGem, setRandomGem] = useState<ForgottenGem | null>(null);
  const [exportingGems, setExportingGems] = useState(false);
  const [gemsExportUrl, setGemsExportUrl] = useState<string | null>(null);
  const [gemsExportError, setGemsExportError] = useState<string | null>(null);

  // --- Recomendador Spotify state ---
  const [mode, setMode] = useState<RecommenderMode>("seed");
  const [baseType, setBaseType] = useState<BaseType>("Artistas");
  const [nSelection, setNSelection] = useState<number>(15);
  const [seedArtist, setSeedArtist] = useState("");
  const [seedReference, setSeedReference] = useState("");
  const [motor, setMotor] = useState<MotorKey>("Universal");
  const [showMotorInfo, setShowMotorInfo] = useState(false);

  const [generating, setGenerating] = useState(false);
  const [recError, setRecError] = useState<string | null>(null);
  const [result, setResult] = useState<RecommendResponse | null>(null);

  const [exportingRecs, setExportingRecs] = useState(false);
  const [recsExportUrl, setRecsExportUrl] = useState<string | null>(null);
  const [recsExportError, setRecsExportError] = useState<string | null>(null);

  useEffect(() => {
    if (subTab !== "gems") return;
    let active = true;
    const loadGems = async () => {
      setGemsLoading(true);
      setGemsError(null);
      try {
        const res = await fetchForgottenGems(selectedPeriod, 500);
        if (active) setGemsData(res);
      } catch (err) {
        if (active) {
          setGemsError(
            err instanceof Error ? err.message : "Error cargando gemas"
          );
        }
      } finally {
        if (active) setGemsLoading(false);
      }
    };
    loadGems();
    return () => {
      active = false;
    };
  }, [subTab, selectedPeriod]);

  const handlePickRandomGem = () => {
    if (!gemsData || gemsData.gems.length === 0) return;
    const idx = Math.floor(Math.random() * gemsData.gems.length);
    setRandomGem(gemsData.gems[idx]);
  };

  const handleExportGemsPlaylist = async () => {
    if (!gemsData || gemsData.gems.length === 0) return;
    setExportingGems(true);
    setGemsExportError(null);
    setGemsExportUrl(null);
    try {
      const tracks = gemsData.gems.slice(0, 100).map((g) => ({
        artist: g.artist_name,
        track: g.track_name,
        track_uri: g.track_uri || undefined,
      }));
      const res = await exportPlaylistToSpotify({
        name: "Gemas Olvidadas",
        description:
          "Reviviendo canciones olvidadas desde mi historial de Spotify.",
        tracks,
        motor: null,
      });
      setGemsExportUrl(res.playlist_url);
    } catch (err) {
      setGemsExportError(
        err instanceof Error ? err.message : "Error exportando playlist"
      );
    } finally {
      setExportingGems(false);
    }
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (mode === "seed" && !seedArtist.trim()) {
      setRecError("Ingresa el nombre de un artista semilla antes de generar.");
      return;
    }

    setGenerating(true);
    setRecError(null);
    setRecsExportUrl(null);
    setRecsExportError(null);

    try {
      const res = await generateRecommendations({
        mode,
        motor,
        period: selectedPeriod,
        base_type: baseType,
        n_selection: nSelection,
        seed_artist: mode === "seed" ? seedArtist.trim() : null,
        seed_reference:
          mode === "seed" && seedReference.trim()
            ? seedReference.trim()
            : null,
      });
      setResult(res);
    } catch (err) {
      setRecError(
        err instanceof Error ? err.message : "Error generando recomendaciones"
      );
    } finally {
      setGenerating(false);
    }
  };

  const handleExportRecs = async () => {
    if (!result || result.recommendations.length === 0) return;
    setExportingRecs(true);
    setRecsExportError(null);
    setRecsExportUrl(null);

    try {
      const pName = result.seed_artist
        ? `Descubrimientos: ${result.seed_artist}`
        : `Recomendaciones ${result.motor}`;
      const pDesc = result.seed_artist
        ? `Descubrimientos musicales afines a ${result.seed_artist} generados por Explorador.`
        : `Descubrimientos generados usando el motor ${result.motor}.`;

      const res = await exportPlaylistToSpotify({
        name: pName,
        description: pDesc,
        tracks: result.recommendations.map((r) => ({
          artist: r.artist,
          item: r.item,
          track_uri: r.track_uri,
        })),
        motor: result.motor,
      });
      setRecsExportUrl(res.playlist_url);
    } catch (err) {
      setRecsExportError(
        err instanceof Error ? err.message : "Error exportando a Spotify"
      );
    } finally {
      setExportingRecs(false);
    }
  };

  const selectedMotorMeta = MOTOR_OPTIONS.find((m) => m.key === motor);
  const top50Gems = gemsData?.gems.slice(0, 50) || [];

  return (
    <section className="space-y-6">
      {/* Sub-tabs: Gemas de Catálogo | Recomendador Spotify */}
      <div className="inline-flex rounded-xl border border-white/[0.08] bg-white/[0.02] p-1">
        <button
          type="button"
          onClick={() => setSubTab("gems")}
          className={`rounded-lg px-4 py-2 text-xs font-bold transition-all sm:text-sm ${
            subTab === "gems"
              ? "bg-white/[0.08] text-white shadow-sm"
              : "text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <span className={subTab === "gems" ? "text-gradient" : ""}>
            Gemas de Catálogo
          </span>
        </button>
        <button
          type="button"
          onClick={() => setSubTab("recommender")}
          className={`rounded-lg px-4 py-2 text-xs font-bold transition-all sm:text-sm ${
            subTab === "recommender"
              ? "bg-white/[0.08] text-white shadow-sm"
              : "text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <span className={subTab === "recommender" ? "text-gradient" : ""}>
            Recomendador Spotify
          </span>
        </button>
      </div>

      {/* ================================================================= */}
      {/* TAB 1: GEMAS DE CATÁLOGO                                          */}
      {/* ================================================================= */}
      {subTab === "gems" && (
        <div className="space-y-5">
          <div>
            <h2 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
              Gemas de Catálogo
            </h2>
            <p className="mt-1 text-sm text-zinc-400">
              Canciones con más de 15 reproducciones históricas que llevas al
              menos 18 meses sin escuchar.
            </p>
          </div>

          {gemsLoading && !gemsData && (
            <div className="glass-surface flex items-center justify-center gap-3 p-12 text-sm text-zinc-400">
              <Loader2 className="h-5 w-5 animate-spin text-sky-400" />
              <span>Buscando gemas olvidadas...</span>
            </div>
          )}

          {gemsError && (
            <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-5 text-sm text-red-200">
              Error cargando gemas: {gemsError}
            </div>
          )}

          {!gemsLoading && gemsData && gemsData.total_gems === 0 && (
            <div className="glass-surface p-8 text-center text-sm text-zinc-400">
              No tienes gemas olvidadas que cumplan este criterio en el período{" "}
              {selectedPeriod}.
            </div>
          )}

          {gemsData && gemsData.total_gems > 0 && (
            <>
              {/* Action row: Seleccionar aleatorio + Exportar playlist */}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <button
                  type="button"
                  onClick={handlePickRandomGem}
                  className="btn-gradient inline-flex items-center gap-2 px-5 py-2.5 text-xs sm:text-sm"
                >
                  <Shuffle className="h-4 w-4" />
                  <span>Seleccionar aleatorio</span>
                </button>

                <button
                  type="button"
                  onClick={handleExportGemsPlaylist}
                  disabled={exportingGems}
                  className="inline-flex items-center gap-2 rounded-full border border-[#1DB954]/40 bg-[#1DB954]/15 px-5 py-2.5 text-xs font-bold text-[#1DB954] transition-all hover:bg-[#1DB954]/25 disabled:opacity-50 sm:text-sm"
                >
                  {exportingGems ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      <span>Creando playlist...</span>
                    </>
                  ) : (
                    <>
                      <ListPlus className="h-4 w-4" />
                      <span>Crear Playlist en Spotify</span>
                    </>
                  )}
                </button>
              </div>

              {gemsExportUrl && (
                <div className="flex items-center justify-between rounded-xl border border-[#1DB954]/35 bg-[#1DB954]/10 px-4 py-3 text-sm text-emerald-200">
                  <span className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-[#1DB954]" />
                    Playlist &ldquo;Gemas Olvidadas&rdquo; lista en Spotify.
                  </span>
                  <a
                    href={gemsExportUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-bold text-[#1DB954] hover:underline"
                  >
                    Abrir en Spotify ↗
                  </a>
                </div>
              )}

              {gemsExportError && (
                <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
                  {gemsExportError}
                </div>
              )}

              {/* Random Gem Spotlight Card */}
              {randomGem && (
                <div className="glass-surface border-sky-400/25 p-5">
                  <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <span className="text-[11px] font-bold uppercase tracking-[0.14em] text-sky-400">
                        Selección Aleatoria
                      </span>
                      <h3 className="mt-1 truncate text-lg font-bold text-white">
                        {randomGem.track_name}
                      </h3>
                      <p className="truncate text-sm text-zinc-400">
                        {randomGem.artist_name}
                      </p>
                      <p className="mt-2 text-xs font-semibold text-sky-400">
                        Escuchada {formatIntCL(randomGem.total_plays)} veces ·
                        Última vez: {randomGem.last_played}
                      </p>
                    </div>
                    <a
                      href={randomGem.spotify_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex flex-shrink-0 items-center justify-center gap-1.5 rounded-full border border-[#1DB954]/50 bg-[#1DB954]/20 px-5 py-2.5 text-xs font-bold text-[#1DB954] transition-all hover:bg-[#1DB954]/30 sm:text-sm"
                    >
                      <span>Abrir en Spotify</span>
                      <span>↗</span>
                    </a>
                  </div>
                </div>
              )}

              {/* Table Caption + Glassmorphism Table */}
              <div className="space-y-2.5">
                {gemsData.total_gems > 50 && (
                  <p className="text-xs text-zinc-400">
                    Mostrando las 50 principales de{" "}
                    {formatIntCL(gemsData.total_gems)} gemas encontradas.
                  </p>
                )}

                <div className="glass-surface overflow-x-auto">
                  <table className="w-full border-collapse text-left">
                    <thead>
                      <tr className="border-b border-white/[0.08] bg-white/[0.04] text-[11px] font-bold uppercase tracking-[0.1em] text-zinc-400">
                        <th className="w-14 px-5 py-3.5">#</th>
                        <th className="px-5 py-3.5">Artista</th>
                        <th className="px-5 py-3.5">Canción</th>
                        <th className="px-5 py-3.5 text-right">
                          Reproducciones
                        </th>
                        <th className="px-5 py-3.5 text-right">
                          Última escucha
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-white/[0.03] text-sm">
                      {top50Gems.map((gem) => (
                        <tr
                          key={`${gem.rank}-${gem.artist_name}-${gem.track_name}`}
                          className="transition-colors hover:bg-white/[0.04]"
                        >
                          <td className="px-5 py-3.5 font-mono font-bold text-sky-400">
                            {gem.rank}
                          </td>
                          <td className="px-5 py-3.5 font-medium text-zinc-300">
                            {gem.artist_name}
                          </td>
                          <td className="px-5 py-3.5 font-semibold text-white">
                            <a
                              href={gem.spotify_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-baseline gap-1 hover:text-sky-400"
                            >
                              <span>{gem.track_name}</span>
                              <span className="text-xs text-zinc-500">↗</span>
                            </a>
                          </td>
                          <td className="px-5 py-3.5 text-right tabular-nums text-zinc-300">
                            {formatIntCL(gem.total_plays)}
                          </td>
                          <td className="px-5 py-3.5 text-right font-mono text-xs text-zinc-400">
                            {gem.last_played}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ================================================================= */}
      {/* TAB 2: RECOMENDADOR SPOTIFY                                       */}
      {/* ================================================================= */}
      {subTab === "recommender" && (
        <div className="space-y-6">
          <div>
            <h2 className="text-xl font-bold tracking-tight text-white sm:text-2xl">
              Recomendador Spotify
            </h2>
            <p className="mt-1 text-sm text-zinc-400">
              Descubre 10 canciones verificadas con 0 reproducciones previas
              guiadas por arquitectura sonora.
            </p>
          </div>

          {/* Control Card */}
          <form onSubmit={handleGenerate} className="glass-surface space-y-5 p-5 sm:p-6">
            {/* Segmented mode selector */}
            <div>
              <span className="mb-2 block text-xs font-bold uppercase tracking-[0.12em] text-zinc-400">
                Modo de Exploración
              </span>
              <div className="inline-flex w-full flex-col gap-1.5 rounded-xl border border-white/[0.08] bg-white/[0.02] p-1 sm:w-auto sm:flex-row">
                <button
                  type="button"
                  onClick={() => setMode("profile")}
                  className={`rounded-lg px-4 py-2 text-xs font-semibold transition-all sm:text-sm ${
                    mode === "profile"
                      ? "bg-white/[0.1] text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  Mi Perfil y Tendencias
                </button>
                <button
                  type="button"
                  onClick={() => setMode("seed")}
                  className={`rounded-lg px-4 py-2 text-xs font-semibold transition-all sm:text-sm ${
                    mode === "seed"
                      ? "bg-white/[0.1] text-white"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  Por Artista Específico (Semilla)
                </button>
              </div>
            </div>

            {/* 2-Column Input Grid */}
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              {/* Column 1 */}
              <div>
                {mode === "profile" ? (
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label
                        htmlFor="base-type-select"
                        className="mb-1.5 block text-xs font-semibold text-zinc-300"
                      >
                        Basar en
                      </label>
                      <select
                        id="base-type-select"
                        value={baseType}
                        onChange={(e) => setBaseType(e.target.value as BaseType)}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3 py-2.5 text-sm text-zinc-100 outline-none focus:border-sky-400"
                      >
                        <option value="Artistas" className="bg-[#0B0F19]">
                          Artistas
                        </option>
                        <option value="Canciones" className="bg-[#0B0F19]">
                          Canciones
                        </option>
                        <option value="Álbumes" className="bg-[#0B0F19]">
                          Álbumes
                        </option>
                      </select>
                    </div>
                    <div>
                      <label
                        htmlFor="n-selection-select"
                        className="mb-1.5 block text-xs font-semibold text-zinc-300"
                      >
                        Cantidad (N)
                      </label>
                      <select
                        id="n-selection-select"
                        value={nSelection}
                        onChange={(e) => setNSelection(Number(e.target.value))}
                        className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3 py-2.5 text-sm text-zinc-100 outline-none focus:border-sky-400"
                      >
                        {[15, 30, 50, 100].map((n) => (
                          <option key={n} value={n} className="bg-[#0B0F19]">
                            Top {n}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor="seed-artist-input"
                        className="mb-1.5 block text-xs font-semibold text-zinc-300"
                      >
                        Artista Semilla
                      </label>
                      <input
                        id="seed-artist-input"
                        type="text"
                        value={seedArtist}
                        onChange={(e) => setSeedArtist(e.target.value)}
                        placeholder="Ej: Luis Miguel, Tom Misch..."
                        className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-500 outline-none transition-colors focus:border-sky-400"
                      />
                    </div>
                    <div>
                      <label
                        htmlFor="seed-reference-input"
                        className="mb-1.5 block text-xs font-semibold text-zinc-300"
                      >
                        Disco o canción (opcional)
                      </label>
                      <input
                        id="seed-reference-input"
                        type="text"
                        value={seedReference}
                        onChange={(e) => setSeedReference(e.target.value)}
                        placeholder="Ej: Aries, Suave..."
                        className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3.5 py-2.5 text-sm text-zinc-100 placeholder:text-zinc-500 outline-none transition-colors focus:border-sky-400"
                      />
                    </div>
                  </div>
                )}
              </div>

              {/* Column 2: Motor selector + Info tooltip */}
              <div className="relative">
                <div className="mb-1.5 flex items-center justify-between">
                  <label
                    htmlFor="motor-select"
                    className="text-xs font-semibold text-zinc-300"
                  >
                    Motor de Recomendación
                  </label>
                  <button
                    type="button"
                    onClick={() => setShowMotorInfo((v) => !v)}
                    onMouseEnter={() => setShowMotorInfo(true)}
                    onMouseLeave={() => setShowMotorInfo(false)}
                    className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-sky-400"
                    aria-label="Información sobre los motores"
                  >
                    <Info className="h-3.5 w-3.5" />
                    <span>Detalle</span>
                  </button>
                </div>
                <select
                  id="motor-select"
                  value={motor}
                  onChange={(e) => setMotor(e.target.value as MotorKey)}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3.5 py-2.5 text-sm text-zinc-100 outline-none focus:border-sky-400"
                >
                  {MOTOR_OPTIONS.map((opt) => (
                    <option key={opt.key} value={opt.key} className="bg-[#0B0F19]">
                      {opt.label}
                    </option>
                  ))}
                </select>

                {showMotorInfo && selectedMotorMeta && (
                  <div className="mt-2 rounded-xl border border-sky-400/25 bg-[#0f1626] p-3 text-xs leading-relaxed text-zinc-300 shadow-lg">
                    <span className="font-bold text-sky-400">
                      {selectedMotorMeta.label}:{" "}
                    </span>
                    {selectedMotorMeta.description}
                  </div>
                )}
              </div>
            </div>

            {/* Full-width Generate Button */}
            <button
              type="submit"
              disabled={generating}
              className="btn-gradient flex w-full items-center justify-center gap-2.5 px-6 py-3.5 text-sm"
            >
              {generating ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>
                    {mode === "seed" && seedArtist.trim()
                      ? `Explorando arquitectura sonora de ${seedArtist.trim()} y verificando en Spotify...`
                      : "Analizando tu perfil histórico y verificando exclusividad en Spotify..."}
                  </span>
                </>
              ) : (
                <>
                  <SlidersHorizontal className="h-4 w-4" />
                  <span>Generar recomendaciones</span>
                </>
              )}
            </button>
          </form>

          {recError && (
            <div className="rounded-2xl border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-200">
              {recError}
            </div>
          )}

          {/* Loading Skeletons */}
          {generating && (
            <div className="space-y-4">
              {[1, 2, 3].map((n) => (
                <div
                  key={n}
                  className="glass-surface animate-pulse space-y-3 p-5"
                >
                  <div className="h-4 w-28 rounded bg-white/10" />
                  <div className="flex items-center gap-3.5">
                    <div className="h-14 w-14 rounded-lg bg-white/10" />
                    <div className="flex-1 space-y-2">
                      <div className="h-5 w-48 rounded bg-white/10" />
                      <div className="h-3.5 w-32 rounded bg-white/[0.06]" />
                    </div>
                  </div>
                  <div className="h-12 w-full rounded bg-white/[0.05]" />
                </div>
              ))}
            </div>
          )}

          {/* Results Action Bar + Recommendation Cards */}
          {!generating && result && result.recommendations.length > 0 && (
            <div className="space-y-5">
              {/* Action Bar */}
              <div className="flex flex-col gap-3 border-b border-white/[0.08] pb-4 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h3 className="text-lg font-bold text-white sm:text-xl">
                    Selección Generada ({result.count})
                  </h3>
                  <p className="mt-0.5 text-xs text-zinc-400 sm:text-sm">
                    {result.seed_artist ? (
                      <>
                        Para{" "}
                        <span className="font-semibold text-zinc-200">
                          {result.seed_artist}
                          {result.seed_reference
                            ? ` — ${result.seed_reference}`
                            : ""}
                        </span>{" "}
                        · Motor:{" "}
                        <span className="font-semibold text-zinc-200">
                          {result.motor}
                        </span>
                      </>
                    ) : (
                      <>
                        Período:{" "}
                        <span className="font-semibold text-zinc-200">
                          {result.period}
                        </span>{" "}
                        · Motor:{" "}
                        <span className="font-semibold text-zinc-200">
                          {result.motor}
                        </span>
                      </>
                    )}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={handleExportRecs}
                  disabled={exportingRecs}
                  className="inline-flex items-center justify-center gap-2 rounded-full border border-[#1DB954]/45 bg-[#1DB954]/15 px-5 py-2.5 text-xs font-bold text-[#1DB954] transition-all hover:bg-[#1DB954]/25 disabled:opacity-50 sm:text-sm"
                >
                  {exportingRecs ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      <span>Exportando...</span>
                    </>
                  ) : (
                    <>
                      <ListPlus className="h-4 w-4" />
                      <span>Exportar a Spotify</span>
                    </>
                  )}
                </button>
              </div>

              {/* Optional Sonic Blueprint callout */}
              {result.sonic_blueprint && (
                <div className="rounded-xl border border-white/[0.08] bg-white/[0.02] px-4 py-3 text-xs leading-relaxed text-zinc-300">
                  <span className="font-bold uppercase tracking-[0.1em] text-purple-300">
                    Ficha Sonora:{" "}
                  </span>
                  {result.sonic_blueprint}
                </div>
              )}

              {recsExportUrl && (
                <div className="flex items-center justify-between rounded-xl border border-[#1DB954]/35 bg-[#1DB954]/10 px-4 py-3 text-sm text-emerald-200">
                  <span className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-[#1DB954]" />
                    Playlist actualizada con éxito en Spotify.
                  </span>
                  <a
                    href={recsExportUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-bold text-[#1DB954] hover:underline"
                  >
                    Abrir playlist ↗
                  </a>
                </div>
              )}

              {recsExportError && (
                <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
                  {recsExportError}
                </div>
              )}

              {/* Recommendation Cards */}
              <div className="space-y-4">
                {result.recommendations.map((rec, idx) => (
                  <RecommendationCard
                    key={`${idx}-${rec.artist}-${rec.item}`}
                    indexNumber={idx + 1}
                    artist={rec.artist}
                    track={rec.item}
                    reason={rec.reason}
                    badge={rec.badge}
                    coverUrl={rec.cover_url}
                    spotifyUrl={rec.spotify_url}
                    pillText={
                      result.seed_artist
                        ? `/ MOTOR: ${result.motor} · SEMILLA: ${result.seed_artist} /`
                        : `/ MOTOR: ${result.motor} /`
                    }
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

"use client";

import React from "react";
import {
  BarChart3,
  BookOpen,
  Compass,
  Loader2,
  Menu,
  RefreshCw,
  X,
} from "lucide-react";
import type { HealthResponse, NavSection } from "@/lib/types";

interface SidebarProps {
  activeSection: NavSection;
  onSelectSection: (section: NavSection) => void;
  selectedPeriod: string;
  availableYears: number[];
  onChangePeriod: (period: string) => void;
  health: HealthResponse | null;
  syncing: boolean;
  syncMessage: string | null;
  onTriggerSync: () => void;
  mobileOpen: boolean;
  onToggleMobile: (open: boolean) => void;
}

const NAV_ITEMS: Array<{
  id: NavSection;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "recommender", label: "Recomendador", icon: Compass },
  { id: "stats", label: "Estadísticas", icon: BarChart3 },
  { id: "diary", label: "Diario", icon: BookOpen },
];

export function Sidebar({
  activeSection,
  onSelectSection,
  selectedPeriod,
  availableYears,
  onChangePeriod,
  health,
  syncing,
  syncMessage,
  onTriggerSync,
  mobileOpen,
  onToggleMobile,
}: SidebarProps) {
  const spotifyConnected = Boolean(health?.spotify?.connected);
  const periodOptions = ["All Time", ...availableYears.map((y) => String(y))];

  const sidebarContent = (
    <div className="flex h-full flex-col gap-6 p-5">
      {/* Brand header */}
      <div className="flex items-center justify-between">
        <div>
          <img
            src="https://storage.googleapis.com/pr-newsroom-wp/1/2018/11/Spotify_Logo_RGB_Green.png"
            alt="Spotify"
            className="h-7 w-auto object-contain"
          />
          <p className="mt-2 text-xs font-semibold uppercase tracking-[0.14em] text-zinc-400">
            My Spotify Stats
          </p>
        </div>
        <button
          type="button"
          onClick={() => onToggleMobile(false)}
          className="rounded-lg p-1.5 text-zinc-400 hover:bg-white/[0.06] hover:text-white lg:hidden"
          aria-label="Cerrar menú"
        >
          <X className="h-5 w-5" />
        </button>
      </div>

      {/* Spotify connection + Live Sync card */}
      <div className="glass-surface p-4">
        <div className="flex items-center justify-between">
          <span className="text-xs font-bold uppercase tracking-[0.1em] text-zinc-300">
            Conexión Spotify
          </span>
          <span className="flex items-center gap-1.5 text-xs font-medium text-zinc-400">
            <span
              className="inline-block h-2 w-2 rounded-full"
              style={{
                backgroundColor: spotifyConnected ? "#1DB954" : "#71717a",
                boxShadow: spotifyConnected
                  ? "0 0 8px rgba(29, 185, 84, 0.8)"
                  : "none",
              }}
            />
            {spotifyConnected ? "Conectado" : "Desconectado"}
          </span>
        </div>

        <button
          type="button"
          onClick={onTriggerSync}
          disabled={syncing}
          className="btn-gradient mt-3.5 flex w-full items-center justify-center gap-2 px-4 py-2.5 text-xs"
        >
          {syncing ? (
            <>
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>Sincronizando...</span>
            </>
          ) : (
            <>
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Live Sync</span>
            </>
          )}
        </button>

        {syncMessage && (
          <p className="mt-2.5 text-center text-[11px] font-medium text-emerald-400">
            {syncMessage}
          </p>
        )}
      </div>

      {/* Global Period Filter */}
      <div>
        <label
          htmlFor="global-period-select"
          className="mb-2 block text-xs font-bold uppercase tracking-[0.12em] text-zinc-400"
        >
          Período Global
        </label>
        <select
          id="global-period-select"
          value={selectedPeriod}
          onChange={(e) => onChangePeriod(e.target.value)}
          className="w-full rounded-xl border border-white/[0.1] bg-[#121826] px-3.5 py-2.5 text-sm font-medium text-zinc-100 outline-none transition-colors focus:border-sky-400"
        >
          {periodOptions.map((opt) => (
            <option key={opt} value={opt} className="bg-[#0B0F19] text-zinc-100">
              {opt}
            </option>
          ))}
        </select>
      </div>

      {/* Navigation */}
      <nav className="flex flex-col gap-1.5" aria-label="Navegación principal">
        <span className="mb-1 text-xs font-bold uppercase tracking-[0.12em] text-zinc-400">
          Navegación
        </span>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onSelectSection(item.id);
                onToggleMobile(false);
              }}
              className={`flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-left text-sm font-semibold transition-all ${
                isActive
                  ? "border border-white/[0.12] bg-white/[0.08] text-white shadow-sm"
                  : "border border-transparent text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200"
              }`}
            >
              <Icon
                className={`h-4 w-4 ${
                  isActive ? "text-sky-400" : "text-zinc-500"
                }`}
              />
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Footer note */}
      <div className="mt-auto border-t border-white/[0.06] pt-4 text-[11px] text-zinc-500">
        Historial extendido (&gt;30s) · Auto-Sync 24/7
      </div>
    </div>
  );

  return (
    <>
      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-white/[0.08] bg-[#0B0F19]/90 px-4 py-3 backdrop-blur-md lg:hidden">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => onToggleMobile(true)}
            className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-2 text-zinc-200"
            aria-label="Abrir navegación"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-bold tracking-tight text-white">
            My Spotify Stats
          </span>
        </div>
        <span className="rounded-full border border-white/[0.08] bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-zinc-300">
          {selectedPeriod}
        </span>
      </header>

      {/* Desktop fixed left sidebar */}
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-72 border-r border-white/[0.08] bg-[#0B0F19]/80 backdrop-blur-xl lg:block">
        {sidebarContent}
      </aside>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm"
            onClick={() => onToggleMobile(false)}
          />
          <aside className="fixed inset-y-0 left-0 z-50 w-72 border-r border-white/[0.08] bg-[#0B0F19] shadow-2xl">
            {sidebarContent}
          </aside>
        </div>
      )}
    </>
  );
}

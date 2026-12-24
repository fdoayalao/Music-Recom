"use client";

import React, { useCallback, useEffect, useState } from "react";
import { fetchHealth, fetchStats, triggerLiveSync } from "@/lib/api";
import type { HealthResponse, NavSection, StatsResponse } from "@/lib/types";
import { DiaryView } from "@/components/DiaryView";
import { NowPlayingBanner } from "@/components/NowPlayingBanner";
import { RecommenderView } from "@/components/RecommenderView";
import { Sidebar } from "@/components/Sidebar";
import { StatsView } from "@/components/StatsView";

export default function HomePage() {
  const [activeSection, setActiveSection] = useState<NavSection>("recommender");
  const [selectedPeriod, setSelectedPeriod] = useState<string>("All Time");
  const [availableYears, setAvailableYears] = useState<number[]>([]);
  const [mobileOpen, setMobileOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);

  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [statsLoading, setStatsLoading] = useState(false);
  const [statsError, setStatsError] = useState<string | null>(null);

  const loadHealth = useCallback(async () => {
    try {
      const res = await fetchHealth();
      setHealth(res);
    } catch {
      // silent fallback
    }
  }, []);

  const loadStats = useCallback(async (period: string) => {
    setStatsLoading(true);
    setStatsError(null);
    try {
      const res = await fetchStats(period);
      setStats(res);
      if (res.available_years?.length) {
        setAvailableYears(res.available_years);
      }
    } catch (err) {
      setStatsError(
        err instanceof Error ? err.message : "Error cargando estadísticas"
      );
    } finally {
      setStatsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadHealth();
  }, [loadHealth]);

  useEffect(() => {
    loadStats(selectedPeriod);
  }, [selectedPeriod, loadStats]);

  const handleTriggerSync = async () => {
    setSyncing(true);
    setSyncMessage(null);
    try {
      const res = await triggerLiveSync();
      setSyncMessage(
        res.inserted > 0
          ? `${res.inserted} reproducciones nuevas.`
          : "Al día (0 nuevas)."
      );
      await Promise.all([loadHealth(), loadStats(selectedPeriod)]);
    } catch (err) {
      setSyncMessage(
        err instanceof Error ? `Error: ${err.message}` : "Error al sincronizar"
      );
    } finally {
      setSyncing(false);
    }
  };

  return (
    <div className="min-h-screen">
      <Sidebar
        activeSection={activeSection}
        onSelectSection={setActiveSection}
        selectedPeriod={selectedPeriod}
        availableYears={availableYears}
        onChangePeriod={setSelectedPeriod}
        health={health}
        syncing={syncing}
        syncMessage={syncMessage}
        onTriggerSync={handleTriggerSync}
        mobileOpen={mobileOpen}
        onToggleMobile={setMobileOpen}
      />

      <main className="lg:pl-72">
        <div className="mx-auto max-w-5xl px-4 py-6 sm:px-8 sm:py-8">
          <div className="mb-6">
            <h1 className="text-2xl font-extrabold tracking-tight text-white sm:text-3xl">
              Music Recommender
            </h1>
          </div>

          <NowPlayingBanner />

          {activeSection === "recommender" && (
            <RecommenderView selectedPeriod={selectedPeriod} />
          )}

          {activeSection === "stats" && (
            <StatsView
              stats={stats}
              loading={statsLoading}
              error={statsError}
              selectedPeriod={selectedPeriod}
            />
          )}

          {activeSection === "diary" && <DiaryView />}
        </div>
      </main>
    </div>
  );
}

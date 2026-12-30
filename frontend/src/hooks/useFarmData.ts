import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import type { StressLevel } from "@/lib/irrigation";
import { actionFromReading, type FarmAction } from "@/lib/farmStatus";

export interface Farm {
  id: string;
  /** Owner's user id (null only for very old rows). */
  user_id: string | null;
  name: string;
  region: string;
  /** Display label only; ownership is `user_id`. */
  owner_name: string;
  size_ha: number;
  latitude: number;
  longitude: number;
  water_quota_liters: number;
  crop_name?: string;
  soil_type?: string;
  top_left_x?: number | null;
  top_left_y?: number | null;
  top_right_x?: number | null;
  top_right_y?: number | null;
  bottom_left_x?: number | null;
  bottom_left_y?: number | null;
  bottom_right_x?: number | null;
  bottom_right_y?: number | null;
}

export interface FarmReading {
  id: string;
  farm_id: string;
  ndvi: number | null;
  soil_moisture_pct: number | null;
  recommended_water_liters: number | null;
  recommended_window_start: string | null;
  recommended_window_end: string | null;
  stress_level: string | null;
  /** Decided by the backend: irrigate (liters > 0) / watch / ok. */
  action?: "irrigate" | "watch" | "ok";
  fetched_at: string;
}

export interface AlertRow {
  id: string;
  farm_id: string | null;
  message: string;
  severity: string;
  channel: string;
  status: string;
  created_at: string;
}

export interface EnrichedFarm extends Farm {
  ndvi: number | null;
  soilMoisture: number | null;
  stress: StressLevel;
  /** From the backend only; "no-data" when the farm has no reading yet. */
  action: FarmAction;
  /** Backend recommendation; 0 when there is no reading. */
  recommendedLiters: number;
  windowStart: string;
  windowEnd: string;
  history: FarmReading[];
  lastReadingAt: string | null;
}

const STRESS_LEVELS: readonly string[] = ["healthy", "moderate", "stressed"];

function toStress(level: string | null | undefined): StressLevel {
  return level && STRESS_LEVELS.includes(level) ? (level as StressLevel) : "unknown";
}

const REFRESH_MS = 5 * 60 * 1000;

async function triggerRefresh() {
  try {
    await api.refreshFarms();
  } catch (e) {
    // Non-fatal: the cached readings will still load below.
    console.warn("/farms/refresh failed", e);
  }
}

export function useFarms() {
  return useQuery({
    queryKey: ["farms-enriched"],
    refetchInterval: REFRESH_MS,
    queryFn: async (): Promise<EnrichedFarm[]> => {
      // Best-effort: ask the backend to refresh, then read.
      await triggerRefresh();

      const [farms, readings] = await Promise.all([
        api.listFarms(),
        api.listAllReadings(),
      ]);

      // Group readings per farm, newest-first (backend already sorts desc).
      const readingsByFarm = new Map<string, FarmReading[]>();
      for (const r of readings) {
        const list = readingsByFarm.get(r.farm_id) ?? [];
        list.push(r);
        readingsByFarm.set(r.farm_id, list);
      }

      return farms.map((f) => {
        const history = readingsByFarm.get(f.id) ?? [];
        const latest = history[0];
        const ndvi = latest?.ndvi ?? null;
        const soil = latest?.soil_moisture_pct ?? null;
        const action = actionFromReading(latest);
        return {
          ...f,
          ndvi,
          soilMoisture: soil,
          stress: toStress(latest?.stress_level),
          action,
          recommendedLiters: action === "no-data" ? 0 : Math.max(0, latest?.recommended_water_liters ?? 0),
          windowStart: latest?.recommended_window_start ?? "—",
          windowEnd: latest?.recommended_window_end ?? "—",
          history,
          lastReadingAt: latest?.fetched_at ?? null,
        };
      });
    },
  });
}

export function useAlerts() {
  return useQuery({
    queryKey: ["alerts"],
    refetchInterval: REFRESH_MS,
    queryFn: () => api.listAlerts(),
  });
}

/** Farms owned by the logged-in user (empty when logged out). */
export function useMyFarms() {
  const query = useFarms();
  const { user } = useAuth();
  const myFarms = useMemo(
    () => (user ? (query.data ?? []).filter((f) => f.user_id === user.id) : []),
    [query.data, user],
  );
  return { ...query, data: myFarms };
}

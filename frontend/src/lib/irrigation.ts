/** Stress from the backend (soil water). "unknown" = no reading yet. */
export type StressLevel = "healthy" | "moderate" | "stressed" | "unknown";

export function stressColor(level: StressLevel): string {
  switch (level) {
    case "healthy": return "hsl(145 60% 42%)";
    case "moderate": return "hsl(38 92% 50%)";
    case "stressed": return "hsl(0 75% 52%)";
    case "unknown": return "hsl(215 14% 60%)";
  }
}

export function formatLiters(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M L`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k L`;
  return `${Math.round(n)} L`;
}

/**
 * Compute area in hectares from 4 geographic corner points.
 * X = latitude, Y = longitude (Java API convention).
 * Uses the Shoelace formula with local meter projection.
 */
export function haFromCorners(
  tLX: number, tLY: number,
  tRX: number, tRY: number,
  bRX: number, bRY: number,
  bLX: number, bLY: number,
): number {
  const centerLat = (tLX + tRX + bRX + bLX) / 4;
  const mPerLat = 111_320;
  const mPerLon = 111_320 * Math.cos((centerLat * Math.PI) / 180);
  const pts = [
    [tLY * mPerLon, tLX * mPerLat],
    [tRY * mPerLon, tRX * mPerLat],
    [bRY * mPerLon, bRX * mPerLat],
    [bLY * mPerLon, bLX * mPerLat],
  ];
  let area = 0;
  for (let i = 0; i < 4; i++) {
    const j = (i + 1) % 4;
    area += pts[i][0] * pts[j][1];
    area -= pts[j][0] * pts[i][1];
  }
  return Math.abs(area) / 2 / 10_000;
}

/** Fallback square polygon when corner data is absent. */
export function farmPolygon(lat: number, lng: number, sizeHa: number): [number, number][] {
  const sideM = Math.sqrt(sizeHa * 10_000) / 2;
  const dLat = sideM / 111_320;
  const dLng = sideM / (111_320 * Math.cos((lat * Math.PI) / 180));
  return [
    [lat + dLat, lng - dLng],
    [lat + dLat, lng + dLng],
    [lat - dLat, lng + dLng],
    [lat - dLat, lng - dLng],
  ];
}

/** Today's date as YYYY-MM-DD in the user's own timezone. */
export function localDateString(d: Date = new Date()): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** Newest recorded irrigation date (YYYY-MM-DD) per farm id. */
export function lastIrrigationByFarm(events: { farm_id: string; date: string }[]): Map<string, string> {
  const last = new Map<string, string>();
  for (const e of events) {
    const prev = last.get(e.farm_id);
    if (!prev || e.date > prev) last.set(e.farm_id, e.date);
  }
  return last;
}

/**
 * True when nothing was recorded in the last `days` days (today included).
 * Without records the soil-water estimate can't know what water was applied.
 */
export function needsIrrigationRecord(
  lastDate: string | null | undefined,
  today: string = localDateString(),
  days = 7,
): boolean {
  if (!lastDate) return true;
  const [y, m, d] = today.split("-").map(Number);
  const cutoff = localDateString(new Date(y, m - 1, d - (days - 1)));
  return lastDate < cutoff;
}

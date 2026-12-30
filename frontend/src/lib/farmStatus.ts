/**
 * What a farm needs today. Decided only by the backend (`action` on each reading);
 * this file just names the values and counts them, so every page shows the same numbers.
 */
export type FarmAction = "irrigate" | "watch" | "ok" | "no-data";

const BACKEND_ACTIONS: readonly string[] = ["irrigate", "watch", "ok"];

/** The backend's action for the latest reading, or "no-data" if there is none (or it's unknown). */
export function actionFromReading(reading: { action?: string | null } | undefined): FarmAction {
  const a = reading?.action;
  return a && BACKEND_ACTIONS.includes(a) ? (a as FarmAction) : "no-data";
}

export type ActionCounts = Record<FarmAction, number>;

export function countActions(farms: { action: FarmAction }[]): ActionCounts {
  const counts: ActionCounts = { irrigate: 0, watch: 0, ok: 0, "no-data": 0 };
  for (const f of farms) counts[f.action] += 1;
  return counts;
}

export function needsIrrigation(farm: { action: FarmAction }): boolean {
  return farm.action === "irrigate";
}

/**
 * Plan 008: the backend decides; the frontend only shows and counts.
 * Before: AttentionToday showed "IRRIGATE TODAY" for any non-healthy field or soil < 35%,
 * even with 0 L, and Overview/Dashboard each counted with a different rule.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";
import { AttentionToday } from "@/components/AttentionToday";
import { actionFromReading, countActions } from "@/lib/farmStatus";
import type { EnrichedFarm } from "@/hooks/useFarmData";

const farmsForOverview: { current: EnrichedFarm[] } = { current: [] };
vi.mock("@/hooks/useFarmData", () => ({
  useFarms: () => ({ data: farmsForOverview.current, isLoading: false }),
}));
vi.mock("@/components/FarmMap", () => ({ FarmMap: () => <div data-testid="map" /> }));

const { default: Overview } = await import("@/pages/Overview");

function farm(id: string, overrides: Partial<EnrichedFarm>): EnrichedFarm {
  return {
    id, user_id: "u-1", name: `Field ${id}`, region: "Pelagonia", owner_name: "Ana P",
    size_ha: 2, latitude: 41.0, longitude: 21.3, water_quota_liters: 100000,
    ndvi: 0.6, soilMoisture: 30, stress: "healthy", action: "ok", recommendedLiters: 0,
    windowStart: "04:00", windowEnd: "04:00", history: [], lastReadingAt: null,
    ...overrides,
  };
}

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}><MemoryRouter>{ui}</MemoryRouter></QueryClientProvider>,
  );
}

function stubForecast(rainTodayMm: number) {
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: true,
    json: async () => ({ daily: {
      time: ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04", "2026-07-05"],
      temperature_2m_max: [30, 30, 30, 30, 30], temperature_2m_min: [18, 18, 18, 18, 18],
      precipitation_sum: [rainTodayMm, 0, 0, 0, 0], weathercode: [61, 0, 0, 0, 0],
    } }),
  })));
}

beforeEach(() => stubForecast(0));
afterEach(() => vi.unstubAllGlobals());

const moderateNoWater = farm("m", { stress: "moderate", soilMoisture: 20, action: "watch", recommendedLiters: 0 });
const needsWater = farm("w", { stress: "stressed", action: "irrigate", recommendedLiters: 24000, windowEnd: "07:00" });

describe("farmStatus helpers", () => {
  it("takes the action from the backend reading", () => {
    expect(actionFromReading({ action: "irrigate" })).toBe("irrigate");
    expect(actionFromReading({ action: "watch" })).toBe("watch");
    expect(actionFromReading({ action: "ok" })).toBe("ok");
  });

  it("gives no-data when there is no reading or an unknown action", () => {
    expect(actionFromReading(undefined)).toBe("no-data");
    expect(actionFromReading({ action: null })).toBe("no-data");
    expect(actionFromReading({ action: "flood-it" })).toBe("no-data");
  });

  it("counts each action", () => {
    const c = countActions([needsWater, moderateNoWater, farm("o", {}), farm("n", { action: "no-data" })]);
    expect(c).toEqual({ irrigate: 1, watch: 1, ok: 1, "no-data": 1 });
  });
});

describe("AttentionToday", () => {
  it("does not say IRRIGATE TODAY for a moderate field with 0 L", () => {
    wrap(<AttentionToday farms={[moderateNoWater]} />);
    expect(screen.queryByText(/IRRIGATE TODAY/)).not.toBeInTheDocument();
    expect(screen.getByText(/0 fields need irrigation today/)).toBeInTheDocument();
    expect(screen.getByText(/1 field is getting drier/)).toBeInTheDocument();
  });

  it("does not use the browser's soil % rule (dry soil but backend says ok)", () => {
    wrap(<AttentionToday farms={[farm("d", { soilMoisture: 5, action: "ok" })]} />);
    expect(screen.queryByText(/IRRIGATE TODAY/)).not.toBeInTheDocument();
    expect(screen.getByText(/No irrigation needed today/)).toBeInTheDocument();
  });

  it("shows the backend's liters for a field to irrigate", () => {
    wrap(<AttentionToday farms={[needsWater, moderateNoWater]} />);
    expect(screen.getAllByText(/IRRIGATE TODAY/)).toHaveLength(1);
    expect(screen.getByText("24.0k L")).toBeInTheDocument();
    expect(screen.getByText(/1 field needs irrigation today/)).toBeInTheDocument();
  });

  it("rain in the forecast does not change the backend's decision", async () => {
    stubForecast(12);
    wrap(<AttentionToday farms={[needsWater]} />);
    expect(await screen.findByText(/Rain forecast today: 12.0 mm/)).toBeInTheDocument();
    expect(screen.getByText(/IRRIGATE TODAY/)).toBeInTheDocument();
    expect(screen.queryByText(/SKIP IRRIGATION/)).not.toBeInTheDocument();
  });
});

describe("counts agree between Dashboard and Overview", () => {
  const farms = [
    needsWater,
    farm("w2", { region: "Polog", stress: "stressed", action: "irrigate", recommendedLiters: 8000 }),
    moderateNoWater,
    farm("o", { region: "Polog" }),
    farm("n", { region: "Polog", action: "no-data", stress: "unknown" }),
  ];

  it("Overview 'Need irrigation' = Dashboard 'Attention today' = region total", () => {
    farmsForOverview.current = farms;
    wrap(<Overview />);
    const card = screen.getByText("Need irrigation").parentElement!;
    expect(within(card).getByText("2")).toBeInTheDocument();

    const regionValues = screen.getAllByText("Irrigate").map((el) => Number(el.nextElementSibling!.textContent));
    expect(regionValues.reduce((a, b) => a + b, 0)).toBe(2);

    wrap(<AttentionToday farms={farms} />);
    expect(screen.getByText(/2 fields need irrigation today/)).toBeInTheDocument();
  });

  it("shows 0 everywhere when nothing needs water", () => {
    farmsForOverview.current = [moderateNoWater];
    wrap(<Overview />);
    const card = screen.getByText("Need irrigation").parentElement!;
    expect(within(card).getByText("0")).toBeInTheDocument();
  });
});

describe("Overview page (plan 009)", () => {
  it("says Smart irrigation for Macedonia", () => {
    farmsForOverview.current = [moderateNoWater];
    wrap(<Overview />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Smart irrigation for Macedonia");
  });

  it("regions list is as tall as the map and scrolls inside on wide screens", () => {
    farmsForOverview.current = [needsWater, moderateNoWater];
    wrap(<Overview />);
    const list = screen.getByTestId("regions-list");
    expect(list).toHaveClass("lg:h-[520px]", "lg:overflow-y-auto");
    expect(screen.getByText("1 region")).toBeInTheDocument();
  });
});


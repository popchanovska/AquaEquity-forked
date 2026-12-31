/**
 * Plan 009: farm pins on the map, the heading, and the regions list next to the map.
 */
import { describe, expect, it, vi } from "vitest";

// jsdom has no SVG layout. Leaflet checks for createSVGRect when it loads and otherwise
// can't draw the field polygons, so add it before Leaflet is imported.
vi.hoisted(() => {
  const proto = globalThis.SVGSVGElement?.prototype as unknown as { createSVGRect?: () => unknown } | undefined;
  if (proto && !proto.createSVGRect) proto.createSVGRect = () => ({});
});
import { fireEvent, render, screen } from "@testing-library/react";
import { FarmMap } from "@/components/FarmMap";
import type { EnrichedFarm } from "@/hooks/useFarmData";

function farm(id: string, overrides: Partial<EnrichedFarm> = {}): EnrichedFarm {
  return {
    id, user_id: "u-1", name: `Field ${id}`, region: "Pelagonia", owner_name: "Ana P",
    size_ha: 2, latitude: 41.0 + Number(id) / 100, longitude: 21.3, water_quota_liters: 100000,
    ndvi: 0.6, soilMoisture: 30, stress: "healthy", action: "ok", recommendedLiters: 0,
    windowStart: "04:00", windowEnd: "04:00", history: [], lastReadingAt: null,
    ...overrides,
  };
}

const pins = (container: HTMLElement) => container.querySelectorAll<HTMLElement>(".farm-pin");

describe("farm pins", () => {
  it("shows one pin per farm, named after the farm", () => {
    const { container } = render(<FarmMap farms={[farm("1"), farm("2")]} />);
    expect(pins(container)).toHaveLength(2);
    expect(screen.getByTitle("Field 1")).toBeInTheDocument();
    expect(screen.getByTitle("Field 2")).toBeInTheDocument();
  });

  it("clicking a pin selects that farm", () => {
    const onSelect = vi.fn();
    const farms = [farm("1"), farm("2")];
    render(<FarmMap farms={farms} onSelect={onSelect} />);
    fireEvent.click(screen.getByTitle("Field 2"));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect).toHaveBeenCalledWith(farms[1]);
  });

  it("pin colour follows the farm's status; a farm with no reading gets a grey pin", () => {
    const { container } = render(
      <FarmMap farms={[farm("1", { stress: "stressed" }), farm("2", { stress: "unknown", action: "no-data" })]} />,
    );
    const [stressed, unknown] = Array.from(pins(container));
    expect(stressed.innerHTML).toContain("hsl(0 75% 52%)");
    expect(unknown.innerHTML).toContain("hsl(215 14% 60%)");
  });

  it("shows no pins when there are no farms", () => {
    const { container } = render(<FarmMap farms={[]} />);
    expect(pins(container)).toHaveLength(0);
  });

  it("updates the pins when the farms change", () => {
    const { container, rerender } = render(<FarmMap farms={[farm("1"), farm("2")]} />);
    rerender(<FarmMap farms={[farm("3")]} />);
    expect(pins(container)).toHaveLength(1);
    expect(screen.getByTitle("Field 3")).toBeInTheDocument();
  });
});

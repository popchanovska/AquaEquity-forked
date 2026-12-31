import { useEffect, useRef } from "react";
import "leaflet/dist/leaflet.css";
import L from "leaflet";
import { type EnrichedFarm } from "@/hooks/useFarmData";
import { farmPolygon, stressColor } from "@/lib/irrigation";

// Fix default icon path issues (defensive — pins use our own inline SVG, not image icons)
delete (L.Icon.Default.prototype as unknown as { _getIconUrl?: unknown })._getIconUrl;

/** A map pin in the farm's status colour, drawn as inline SVG (no image files). */
function pinIcon(color: string): L.DivIcon {
  return L.divIcon({
    className: "farm-pin",
    html: `<svg width="26" height="36" viewBox="0 0 26 36" aria-hidden="true">
      <path d="M13 1C6.4 1 1 6.3 1 12.9 1 22 13 35 13 35s12-13 12-22.1C25 6.3 19.6 1 13 1z"
        fill="${color}" stroke="white" stroke-width="2"/>
      <circle cx="13" cy="13" r="4.5" fill="white"/>
    </svg>`,
    iconSize: [26, 36],
    iconAnchor: [13, 35],
    tooltipAnchor: [0, -32],
  });
}

function farmTooltip(farm: EnrichedFarm): string {
  return `<div class="text-xs">
          <div class="font-semibold">${farm.name}</div>
          <div>NDVI: ${farm.ndvi?.toFixed(2) ?? "—"}</div>
          <div>Soil: ${farm.soilMoisture?.toFixed(0) ?? "—"}%</div>
          <div class="capitalize">Stress: ${farm.stress}</div>
        </div>`;
}

interface Props {
  farms: EnrichedFarm[];
  onSelect?: (farm: EnrichedFarm) => void;
  height?: string;
}

const MK_CENTER: L.LatLngExpression = [41.6, 21.7];

export function FarmMap({ farms, onSelect, height = "520px" }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const farmsLayerRef = useRef<L.LayerGroup | null>(null);
  const onSelectRef = useRef(onSelect);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = L.map(containerRef.current, {
      center: MK_CENTER,
      zoom: 8,
      scrollWheelZoom: false,
      zoomControl: true,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    }).addTo(map);

    const farmsLayer = L.layerGroup().addTo(map);
    mapRef.current = map;
    farmsLayerRef.current = farmsLayer;

    const resizeTimer = window.setTimeout(() => map.invalidateSize(), 150);

    return () => {
      window.clearTimeout(resizeTimer);
      map.remove();
      mapRef.current = null;
      farmsLayerRef.current = null;
    };
  }, []);

  useEffect(() => {
    const layer = farmsLayerRef.current;
    const map = mapRef.current;
    if (!layer || !map) return;

    layer.clearLayers();

    const bounds = L.latLngBounds([]);

    farms.forEach((farm) => {
      const color = stressColor(farm.stress);
      const hasCorners =
        farm.top_left_x != null && farm.top_left_y != null &&
        farm.top_right_x != null && farm.top_right_y != null &&
        farm.bottom_right_x != null && farm.bottom_right_y != null &&
        farm.bottom_left_x != null && farm.bottom_left_y != null;
      const positions: L.LatLngExpression[] = hasCorners
        ? [
            [farm.top_left_x!, farm.top_left_y!],
            [farm.top_right_x!, farm.top_right_y!],
            [farm.bottom_right_x!, farm.bottom_right_y!],
            [farm.bottom_left_x!, farm.bottom_left_y!],
          ]
        : farmPolygon(farm.latitude, farm.longitude, farm.size_ha) as L.LatLngExpression[];

      const polygon = L.polygon(positions, {
        color,
        weight: 2,
        fillColor: color,
        fillOpacity: 0.45,
      });

      polygon.bindTooltip(farmTooltip(farm), { direction: "top", offset: [0, -4], opacity: 1 });
      polygon.on("click", () => onSelectRef.current?.(farm));
      polygon.addTo(layer);
      bounds.extend(polygon.getBounds());

      // Fields are small; the pin makes each farm easy to find and click at any zoom.
      const pin = L.marker([farm.latitude, farm.longitude], {
        icon: pinIcon(color),
        title: farm.name,
        alt: farm.name,
        keyboard: true,
        riseOnHover: true,
      });
      pin.bindTooltip(farmTooltip(farm), { direction: "top", opacity: 1 });
      pin.on("click", () => onSelectRef.current?.(farm));
      pin.addTo(layer);
    });

    if (bounds.isValid()) map.fitBounds(bounds.pad(0.45), { maxZoom: 8 });
  }, [farms]);

  return (
    <div className="rounded-xl overflow-hidden border shadow-elev-md" style={{ height }}>
      <div ref={containerRef} className="h-full w-full" />
    </div>
  );
}

// Force Leaflet to recompute size when container becomes visible
export function useFixLeafletSize() {
  useEffect(() => {
    const t = window.setTimeout(() => window.dispatchEvent(new Event("resize")), 200);
    return () => window.clearTimeout(t);
  }, []);
}

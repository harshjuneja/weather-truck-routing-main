import { useEffect, useRef } from "react";
import { RISK_COLORS, ROUTE_COLORS, fmtTime } from "./util";

// Heat intensity for risk levels 0..4 (Low .. No Travel)
const INTENSITY = [0.15, 0.4, 0.6, 0.8, 1.0];
const HEAT_OPTIONS = {
  radius: 32,
  blur: 22,
  minOpacity: 0.35,
  max: 1.0,
  gradient: { 0.1: RISK_COLORS[0], 0.4: RISK_COLORS[1], 0.6: RISK_COLORS[2], 0.8: RISK_COLORS[3], 1.0: RISK_COLORS[4] },
};

export default function MapView({ plan, selected, onSelect, heat, hour, showHeat }) {
  const box = useRef(null);
  const map = useRef(null);
  const routeLayer = useRef(null);
  const pointLayer = useRef(null);
  const heatLayer = useRef(null);

  // create the map once
  useEffect(() => {
    const L = window.L;
    map.current = L.map(box.current).setView([39.5, -98.35], 4);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map.current);
    routeLayer.current = L.layerGroup().addTo(map.current);
    pointLayer.current = L.layerGroup().addTo(map.current);
    return () => {
      map.current.remove();
      heatLayer.current = null;
    };
  }, []);

  // zoom to the trip when a new plan arrives
  useEffect(() => {
    if (!plan) return;
    const L = window.L;
    const all = plan.routes.flatMap((r) => r.geometry);
    map.current.fitBounds(L.latLngBounds(all), { padding: [30, 30] });
  }, [plan]);

  // draw routes (selected one on top)
  useEffect(() => {
    const L = window.L;
    routeLayer.current.clearLayers();
    if (!plan) return;
    const order = plan.routes.map((_, i) => i).filter((i) => i !== selected).concat(selected);
    order.forEach((i) => {
      const r = plan.routes[i];
      const active = i === selected;
      L.polyline(r.geometry, {
        color: ROUTE_COLORS[i % ROUTE_COLORS.length],
        weight: active ? 7 : 4,
        opacity: active ? 0.95 : 0.55,
        dashArray: active ? null : "6 8",
      })
        .on("click", () => onSelect(i))
        .bindTooltip(`Route ${i + 1}${i === plan.recommended ? " (recommended)" : ""}`, { sticky: true })
        .addTo(routeLayer.current);
    });
    const o = plan.origin;
    const d = plan.destination;
    L.marker([o.lat, o.lon]).bindPopup(`<b>Origin</b><br>${o.name}`).addTo(routeLayer.current);
    L.marker([d.lat, d.lon]).bindPopup(`<b>Destination</b><br>${d.name}`).addTo(routeLayer.current);
  }, [plan, selected, onSelect]);

  // checkpoints of the selected route
  useEffect(() => {
    const L = window.L;
    pointLayer.current.clearLayers();
    if (!plan) return;
    plan.routes[selected].checkpoints.forEach((c) => {
      L.circleMarker([c.lat, c.lon], {
        radius: 7,
        color: "#fff",
        weight: 2,
        fillColor: RISK_COLORS[c.risk],
        fillOpacity: 1,
      })
        .bindPopup(
          `<b>Mile ${c.mile}</b> &mdash; ${c.risk_label}<br>ETA ${fmtTime(c.eta)}<br>` +
            `Wind ${c.wind_mph} mph<br>Rain ${c.rain_in_hr} in/hr<br>Snow ${c.snow_in_hr} in/hr`
        )
        .addTo(pointLayer.current);
    });
  }, [plan, selected]);

  // heatmap: swapping data only, no network calls, so the slider stays smooth
  useEffect(() => {
    const L = window.L;
    if (!showHeat || !heat) {
      if (heatLayer.current) {
        map.current.removeLayer(heatLayer.current);
        heatLayer.current = null;
      }
      return;
    }
    const frame = heat.frames[Math.min(hour, heat.frames.length - 1)];
    const data = heat.points.map(([lat, lon], i) => [lat, lon, INTENSITY[frame[i]]]);
    if (!heatLayer.current) {
      heatLayer.current = L.heatLayer(data, HEAT_OPTIONS).addTo(map.current);
    } else {
      heatLayer.current.setLatLngs(data);
    }
  }, [heat, hour, showHeat]);

  return <div ref={box} className="map" />;
}

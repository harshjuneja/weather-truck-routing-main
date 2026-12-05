import { useRef, useState } from "react";
import MapView from "./MapView";
import { assessHeatmap, assessRoutes, getRoutes } from "./api";
import { fetchWeather } from "./weather";
import { RISK_COLORS, RISK_LABELS, ROUTE_COLORS, fmtDuration, fmtTime, toLocalInput } from "./util";

function defaultDeparture() {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  return toLocalInput(d);
}

export default function App() {
  const [form, setForm] = useState({
    origin: "Chicago, IL",
    destination: "Denver, CO",
    departure: defaultDeparture(),
    load: 42000,
  });
  const [plan, setPlan] = useState(null);
  const [selected, setSelected] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [heat, setHeat] = useState(null);
  const [heatState, setHeatState] = useState("idle"); // idle | loading | error
  const [showHeat, setShowHeat] = useState(true);
  const [hour, setHour] = useState(0);
  const requestId = useRef(0);

  const update = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  async function onSubmit(e) {
    e.preventDefault();
    const id = ++requestId.current; // ignore answers from older submissions
    setLoading(true);
    setError("");
    setPlan(null);
    setHeat(null);
    setHeatState("idle");
    setHour(0);
    try {
      const departure = new Date(form.departure).toISOString();
      const load_lb = Number(form.load);

      // 1) routes and checkpoint ETAs from our backend
      const base = await getRoutes({ origin: form.origin, destination: form.destination, departure });
      if (id !== requestId.current) return;

      // 2) the forecast is downloaded here in the browser (each visitor has their own quota)
      const points = base.routes.flatMap((r) => r.checkpoints.map((c) => [c.lat, c.lon]));
      const hours = Math.max(...base.routes.map((r) => r.duration_hours)) + 2;
      const tripEnd = new Date(Date.parse(base.departure) + hours * 3600 * 1000).toISOString();
      const wx = await fetchWeather(points, base.departure, tripEnd);
      if (id !== requestId.current) return;

      // 3) the backend applies the risk rules and picks the recommended route
      const assessed = await assessRoutes({
        routes: base.routes.map((r) => ({
          distance_miles: r.distance_miles,
          duration_hours: r.duration_hours,
          checkpoints: r.checkpoints,
        })),
        series: wx.series,
        base: wx.base,
        load_lb,
      });
      if (id !== requestId.current) return;

      const result = {
        ...base,
        load_lb,
        routes: base.routes.map((r, i) => ({
          ...r,
          checkpoints: assessed.routes[i].checkpoints,
          summary: assessed.routes[i].summary,
        })),
        recommended: assessed.recommended,
        reason: assessed.reason,
      };
      setPlan(result);
      setSelected(result.recommended);
      setLoading(false);

      // heatmap loads in the background so the routes show up immediately
      setHeatState("loading");
      const heatEnd = new Date(Date.parse(base.departure) + 49 * 3600 * 1000).toISOString();
      fetchWeather(result.corridor_points, base.departure, heatEnd)
        .then((hw) =>
          assessHeatmap({
            points: result.corridor_points,
            series: hw.series,
            base: hw.base,
            start: base.departure,
            load_lb,
          })
        )
        .then((h) => {
          if (id !== requestId.current) return;
          setHeat(h);
          setHeatState("idle");
        })
        .catch(() => id === requestId.current && setHeatState("error"));
    } catch (err) {
      if (id !== requestId.current) return;
      setError(err.message || "Something went wrong.");
      setLoading(false);
    }
  }

  const route = plan ? plan.routes[selected] : null;
  const heatTime = heat ? new Date(new Date(heat.start).getTime() + hour * 3600 * 1000) : null;

  return (
    <div className="layout">
      <aside className="sidebar">
        <h1>Weather-Aware Truck Routing</h1>

        <form onSubmit={onSubmit} className="card">
          <label>
            Origin
            <input value={form.origin} onChange={update("origin")} required />
          </label>
          <label>
            Destination
            <input value={form.destination} onChange={update("destination")} required />
          </label>
          <label>
            Departure
            <input type="datetime-local" value={form.departure} onChange={update("departure")} required />
          </label>
          <label>
            Load weight (lb)
            <input type="number" min="0" max="120000" step="500" value={form.load} onChange={update("load")} required />
          </label>
          <button disabled={loading}>{loading ? "Planning…" : "Find safest route"}</button>
        </form>

        {error && <div className="alert error">{error}</div>}
        {plan?.warnings.map((w) => (
          <div key={w} className="alert warn">{w}</div>
        ))}

        {plan && (
          <>
            <div className="alert info">
              <b>Recommended: Route {plan.recommended + 1}.</b> {plan.reason}
            </div>

            <h2>Routes</h2>
            {plan.routes.map((r, i) => {
              const total = r.summary.miles_by_level.reduce((a, b) => a + b, 0) || 1;
              return (
                <button
                  key={r.id}
                  className={`route ${i === selected ? "active" : ""}`}
                  onClick={() => setSelected(i)}
                >
                  <div className="route-head">
                    <span className="dot" style={{ background: ROUTE_COLORS[i % ROUTE_COLORS.length] }} />
                    <b>Route {i + 1}</b>
                    {i === plan.recommended && <span className="badge good">Recommended</span>}
                    {r.tags.map((t) => (
                      <span key={t} className="badge">{t}</span>
                    ))}
                  </div>
                  <div className="route-stats">
                    {r.distance_miles} mi · {fmtDuration(r.duration_hours)} · arrives {fmtTime(r.arrival)}
                  </div>
                  <div className="riskbar" title="Miles at each risk level">
                    {r.summary.miles_by_level.map((m, lvl) =>
                      m > 0 ? <span key={lvl} style={{ width: `${(m / total) * 100}%`, background: RISK_COLORS[lvl] }} /> : null
                    )}
                  </div>
                  <div className="route-risk">
                    {[2, 3, 4].map((lvl) => (
                      <span key={lvl}>{RISK_LABELS[lvl]}: {r.summary.miles_by_level[lvl]} mi</span>
                    ))}
                    <span>Avg risk: {r.summary.avg_risk}</span>
                  </div>
                </button>
              );
            })}

            <h2>Checkpoints — Route {selected + 1}</h2>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Mile</th><th>ETA</th><th>Wind</th><th>Rain</th><th>Snow</th><th>Risk</th></tr>
                </thead>
                <tbody>
                  {route.checkpoints.map((c) => (
                    <tr key={c.mile}>
                      <td>{c.mile}</td>
                      <td>{fmtTime(c.eta)}</td>
                      <td>{c.wind_mph}</td>
                      <td>{c.rain_in_hr}</td>
                      <td>{c.snow_in_hr}</td>
                      <td><span className="pill" style={{ background: RISK_COLORS[c.risk] }}>{c.risk_label}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="hint">Wind in mph · rain and snow in inches/hour · times in your local time</p>
          </>
        )}
      </aside>

      <main className="mapwrap">
        <MapView plan={plan} selected={selected} onSelect={setSelected} heat={heat} hour={hour} showHeat={showHeat} />

        {plan && (
          <div className="heatbar">
            <label className="check">
              <input type="checkbox" checked={showHeat} onChange={(e) => setShowHeat(e.target.checked)} />
              Weather risk heatmap
            </label>
            {heatState === "loading" && <span>Loading forecast…</span>}
            {heatState === "error" && <span className="err">Heatmap unavailable</span>}
            {heat && (
              <>
                <input
                  type="range"
                  min="0"
                  max="48"
                  value={hour}
                  onChange={(e) => setHour(Number(e.target.value))}
                  aria-label="Forecast hour after departure"
                />
                <span className="heat-label">+{hour}h · {fmtTime(heatTime.toISOString())}</span>
              </>
            )}
            <div className="legend">
              {RISK_LABELS.map((l, i) => (
                <span key={l}><i style={{ background: RISK_COLORS[i] }} />{l}</span>
              ))}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

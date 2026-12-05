// In dev the Vite proxy forwards /api to Django. In production set VITE_API_URL.
const BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

async function post(path, body) {
  let res;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Cannot reach the server. Is the backend running?");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

// step 1: routes + checkpoint positions and ETAs (no weather yet)
export const getRoutes = (payload) => post("/api/routes", payload);
// step 2: send the browser-downloaded forecast back for risk scoring + recommendation
export const assessRoutes = (payload) => post("/api/assess", payload);
export const assessHeatmap = (payload) => post("/api/heatmap-assess", payload);

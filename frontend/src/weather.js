// Downloads the hourly forecast straight from Open-Meteo in the visitor's browser,
// so every visitor uses their own free quota (a shared server IP would run out).
// Risk rules and the route recommendation still live in the Django backend.
const URL = "https://api.open-meteo.com/v1/forecast";
const DAY = 86400000;
const CHUNK = 50;
const TTL = 60 * 60 * 1000; // keep results for 1 hour
const cache = new Map();

const dateOf = (ms) => new Date(ms).toISOString().slice(0, 10);

/**
 * points: [[lat, lon], ...]; startIso/endIso: ISO timestamps (UTC).
 * Returns { series, base } where series[i] = { wind, rain, snow } (hourly arrays,
 * mph and inches/hour) and base = 00:00 UTC of the first forecast day.
 */
export async function fetchWeather(points, startIso, endIso) {
  const today = Date.parse(new Date().toISOString().slice(0, 10));
  const lastDay = today + 15 * DAY;
  const start = Math.max(Date.parse(startIso.slice(0, 10)), today);
  if (start > lastDay) {
    throw new Error("Forecasts only cover the next 16 days. Choose an earlier departure.");
  }
  const end = Math.min(Math.max(Date.parse(endIso.slice(0, 10)), start), lastDay);
  const startDate = dateOf(start);
  const endDate = dateOf(end);

  // round to 0.1 degree (~7 miles): nearby points share one lookup
  const keys = points.map(([lat, lon]) => `${lat.toFixed(1)},${lon.toFixed(1)}`);
  const cacheKey = (k) => `${k}|${startDate}|${endDate}`;
  const fresh = (k) => {
    const hit = cache.get(cacheKey(k));
    return hit && Date.now() - hit.at < TTL ? hit.value : null;
  };

  const missing = [...new Set(keys)].filter((k) => !fresh(k));
  const chunks = [];
  for (let i = 0; i < missing.length; i += CHUNK) chunks.push(missing.slice(i, i + CHUNK));

  await Promise.all(
    chunks.map(async (chunk) => {
      const params = new URLSearchParams({
        latitude: chunk.map((k) => k.split(",")[0]).join(","),
        longitude: chunk.map((k) => k.split(",")[1]).join(","),
        hourly: "wind_speed_10m,rain,snowfall",
        wind_speed_unit: "mph",
        precipitation_unit: "inch",
        timezone: "GMT",
        start_date: startDate,
        end_date: endDate,
      });
      let res;
      try {
        res = await fetch(`${URL}?${params}`);
      } catch {
        throw new Error("Could not reach the weather service. Check your internet connection.");
      }
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        const reason = String(data?.reason || res.status);
        throw new Error(
          /limit/i.test(reason)
            ? "The weather provider's free request limit was reached. Please try again later."
            : `Weather service error: ${reason}`
        );
      }
      const list = Array.isArray(data) ? data : [data];
      if (list.length !== chunk.length) throw new Error("Weather service returned an unexpected response.");
      list.forEach((item, i) => {
        const h = item.hourly || {};
        cache.set(cacheKey(chunk[i]), {
          at: Date.now(),
          value: { wind: h.wind_speed_10m || [], rain: h.rain || [], snow: h.snowfall || [] },
        });
      });
    })
  );

  return {
    series: keys.map((k) => cache.get(cacheKey(k)).value),
    base: `${startDate}T00:00:00+00:00`,
  };
}

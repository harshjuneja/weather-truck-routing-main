export const RISK_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"];
export const RISK_COLORS = ["#2e9e5b", "#d4b106", "#e67e22", "#d63031", "#6c0e23"];
export const ROUTE_COLORS = ["#2563eb", "#9333ea", "#0891b2"];

export function fmtDuration(hours) {
  const total = Math.round(hours * 60);
  return `${Math.floor(total / 60)}h ${String(total % 60).padStart(2, "0")}m`;
}

export function fmtTime(iso) {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// Value for <input type="datetime-local">, in the user's local time.
export function toLocalInput(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export const escape = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", "\"":"&quot;", "'":"&#39;",
})[char]);

export const number = (value, digits=2) => Number.isFinite(value)
  ? new Intl.NumberFormat("en-US", {minimumFractionDigits:digits,maximumFractionDigits:digits}).format(value)
  : "—";
export const money = value => Number.isFinite(value) ? `${value < 0 ? "−" : ""}$${number(Math.abs(value))}` : "—";
export const compact = value => Number.isFinite(value)
  ? new Intl.NumberFormat("en-US", {notation:"compact",maximumFractionDigits:2}).format(value)
  : "—";
export const sign = value => value > 0 ? "+" : value < 0 ? "−" : "";
export const direction = value => value > 0 ? "up" : value < 0 ? "down" : "muted";
export const pct = value => Number.isFinite(value)
  ? `${sign(value)}${number(Math.abs(value) * 100,2)}%` : "—";
export const readableDate = (stamp, year=false) => {
  if (!stamp) return "—";
  const value = new Date(`${stamp.slice(0,10)}T12:00:00Z`);
  return Number.isNaN(+value) ? "—" : new Intl.DateTimeFormat("en-US", {
    month:"short",day:"numeric",year:year ? "numeric" : undefined,timeZone:"UTC",
  }).format(value);
};
export const clock = (stamp, day=false) => {
  const value = new Date(stamp || "invalid");
  return Number.isNaN(+value) ? "—" : new Intl.DateTimeFormat("en-US", {
    month:day ? "short" : undefined,day:day ? "numeric" : undefined,
    hour:"numeric",minute:"2-digit",timeZoneName:day ? "short" : undefined,
  }).format(value);
};
export const relativeDay = (stamp, day) => {
  if (!stamp || !day) return "—";
  const difference = Math.round((Date.parse(stamp) - Date.parse(day)) / 86400000);
  return difference === 0 ? "Today" : difference === 1 ? "1 day" : difference > 0 ? `${difference} days` : "—";
};
export const icon = name => `<i class="icon i-${name}" aria-hidden="true"></i>`;
export const tag = (text, tone="") => `<span class="tag ${tone}">${escape(text)}</span>`;
export const button = (action, text, iconName, cls="") =>
  `<button type="button" class="button ${cls}" data-action="${action}">${iconName ? icon(iconName) : ""}${escape(text)}</button>`;
export const pressed = value => `aria-pressed="${Boolean(value)}"`;
export const link = (url, name, cls="source-link") => {
  let value;
  try { value = new URL(url); } catch { return escape(name); }
  if (value.protocol !== "https:" || value.username || value.password) return escape(name);
  return `<a class="${cls}" href="${escape(value.href)}" target="_blank" rel="noopener noreferrer">${escape(name)}</a>`;
};
export const panelHead = (title, iconName, extra="") =>
  `<div class="panel-head"><h2>${iconName ? icon(iconName) : ""}${escape(title)}</h2>${extra}</div>`;

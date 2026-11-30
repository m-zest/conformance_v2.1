const int = new Intl.NumberFormat("en-US");
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export const num = (n: number | null | undefined) => (n == null ? "0" : int.format(Math.round(n)));
export const short = (n: number | null | undefined) =>
  n == null ? "0" : Math.abs(n) < 10000 ? int.format(Math.round(n)) : compact.format(n);
export const pct = (n: number | null | undefined, digits = 1) => (n ?? 0).toFixed(digits) + "%";
export const money = (n: number | null | undefined) =>
  n == null ? "$0.00" : n >= 1000 ? "$" + compact.format(n) : "$" + n.toFixed(2);
export const ms = (n: number | null | undefined) =>
  n == null ? "" : n >= 1000 ? (n / 1000).toFixed(1) + " s" : (n < 10 ? n.toFixed(1) : Math.round(n)) + " ms";

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function fullDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return Math.floor(seconds / 60) + " min ago";
  if (seconds < 86400) return Math.floor(seconds / 3600) + " h ago";
  const days = Math.floor(seconds / 86400);
  return days === 1 ? "yesterday" : days < 30 ? days + " days ago" : new Date(iso).toLocaleDateString();
}

export function bucketLabel(iso: string, unit: "hour" | "day"): string {
  const d = new Date(iso);
  return unit === "hour"
    ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

export function initials(name: string | null | undefined): string {
  const parts = (name ?? "?").trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export const titleCase = (text: string) => text.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

/* Environmental figures. A range keeps one unit for both ends, chosen from the larger value. */
type Unit = [number, string];
const MASS: Unit[] = [[1000, "t"], [1, "kg"], [0.001, "g"], [0.000001, "mg"]];
const ENERGY: Unit[] = [[1000, "MWh"], [1, "kWh"], [0.001, "Wh"], [0.000001, "mWh"]];
const VOLUME: Unit[] = [[1000, "m³"], [1, "L"], [0.001, "mL"]];

function pickUnit(units: Unit[], value: number): Unit {
  return units.find(([factor]) => Math.abs(value) >= factor) ?? units[units.length - 1];
}

function sig(value: number): string {
  if (value === 0) return "0";
  const digits = Math.abs(value) >= 100 ? 0 : Math.abs(value) >= 10 ? 1 : 2;
  return value.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

function measure(units: Unit[], min: number | null | undefined, max?: number | null): string {
  if (min == null) return "";
  const top = max ?? min;
  const [factor, label] = pickUnit(units, top || min);
  if (max == null || Math.abs(max - min) <= Math.abs(max) * 0.005) return `${sig(min / factor)} ${label}`;
  return `${sig(min / factor)}–${sig(max / factor)} ${label}`;
}

export interface Range { min: number; max: number }
export const co2 = (r: Range | null | undefined) => (r ? measure(MASS, r.min, r.max) : "");
export const kwh = (r: Range | null | undefined) => (r ? measure(ENERGY, r.min, r.max) : "");
export const litres = (r: Range | null | undefined) => (r ? measure(VOLUME, r.min, r.max) : "");
export const co2One = (kg: number) => measure(MASS, kg);
export const hasFigures = (r: Range | null | undefined) => !!r && (r.min > 0 || r.max > 0);

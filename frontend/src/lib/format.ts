// Display formatting for dates, money, counts and percentages. "—" always means unknown.
import type { Reference } from "./api";

// --- Dates (YYYY-MM-DD strings, in local time) --------------------------------------------------

const isoDate = (d: Date) =>
  [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");

export const today = () => isoDate(new Date());

/** The first day of the month ``count`` months before ``date``. */
export function monthsAgo(date: string, count: number) {
  const [year, month] = date.split("-").map(Number);
  return isoDate(new Date(year, month - 1 - count, 1));
}

/** The same calendar date a year earlier (29 February becomes 28 February). */
export function yearAgo(date: string) {
  const [year, month, day] = date.split("-").map(Number);
  const lastDay = new Date(year - 1, month, 0).getDate();
  return isoDate(new Date(year - 1, month - 1, Math.min(day, lastDay)));
}

export function dateLabel(value?: string | null) {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? value + "T00:00:00" : value);
  return Number.isNaN(d.valueOf())
    ? value
    : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

// --- Numbers -----------------------------------------------------------------------------------

const rupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
const compactRupees = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  notation: "compact",
  maximumFractionDigits: 1,
});
const counts = new Intl.NumberFormat("en-US");
const percents = [0, 1].map(
  (digits) => new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: digits }),
);
const signedPercents = new Intl.NumberFormat("en-IN", {
  style: "percent",
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});

const known = (value: string | number | null | undefined): value is string | number =>
  value != null && value !== "" && Number.isFinite(Number(value));

/** INR, e.g. ₹1,23,456.75, or compact (₹1.2L, ₹3.4Cr). */
export function money(value: string | number | null | undefined, compact = false) {
  return known(value) ? (compact ? compactRupees : rupees).format(Number(value)) : "—";
}

export const integer = (value: number | null | undefined) => (value == null ? "—" : counts.format(value));

/** A ratio (0.532) as a percentage (53.2%). */
export const ratio = (value: string | number | null | undefined, digits: 0 | 1 = 1) =>
  known(value) ? percents[digits].format(Number(value)) : "—";

/** A signed ratio (0.05 → +5%, -0.02 → -2%). */
export const signedRatio = (value: string | number | null | undefined) =>
  known(value) ? signedPercents.format(Number(value)) : "—";

/** ``part`` as a whole-number percentage of ``whole``. */
export const percent = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) + "%" : "—");

/** Signed change from ``previous`` to ``current``, or null without a positive baseline. */
export function percentChange(current?: string | null, previous?: string | null) {
  const baseline = Number(previous);
  if (current == null || !(baseline > 0)) return null;
  return signedPercents.format((Number(current) - baseline) / baseline);
}

// --- Labels ------------------------------------------------------------------------------------

/** "salary_band" → "Salary Band". */
export const pretty = (value?: string | null) =>
  value ? value.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "—";

export const initials = (name: string) =>
  name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase())
    .join("");

/** The name of a country, department, title or grade by its id or code. */
export function refName(items: Reference[] | undefined, key: string | null | undefined) {
  if (!key) return "Unassigned";
  return items?.find((item) => (item.id || item.code) === key)?.name || key;
}

export const componentFields = [
  ["base_amount", "Base salary"],
  ["fixed_allowance_amount", "Fixed allowances"],
  ["annual_variable", "Target variable pay"],
  ["annual_employer_contributions", "Employer contributions"],
  ["annual_benefits", "Benefits"],
  ["annual_equity", "Annualized equity"],
] as const;

export const bandLabels: Record<string, string> = {
  below: "Below band",
  within: "Within band",
  above: "Above band",
  unassigned: "Unassigned",
  unavailable: "Unavailable",
};

/** Human-friendly formatting for Indian real-estate data. */

const inrFull = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inrNumber = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

/** ₹85,00,000 */
export function formatINR(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) return "—";
  return inrFull.format(amount);
}

/** ₹85 L · ₹1.25 Cr · ₹35,000 */
export function formatPriceShort(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || Number.isNaN(amount) || amount <= 0) return "—";
  if (amount >= 1_00_00_000) {
    return `₹${compact.format(amount / 1_00_00_000)} Cr`;
  }
  if (amount >= 1_00_000) {
    return `₹${compact.format(amount / 1_00_000)} L`;
  }
  if (amount >= 1_000) {
    return `₹${compact.format(amount / 1_000)}k`;
  }
  return `₹${inrNumber.format(amount)}`;
}

/** 950 → "950 sq ft"; keeps the original unit when useful. */
export function formatArea(sqft: number | null | undefined, inputValue?: number | null, inputUnit?: string | null): string {
  if (!sqft) return "—";
  const base = `${compact.format(sqft)} sq ft`;
  if (inputUnit && inputUnit !== "sqft" && inputValue) {
    return `${compact.format(inputValue)} ${inputUnit} · ${base}`;
  }
  return base;
}

export function formatBhk(bhk: number | null | undefined): string {
  if (!bhk) return "—";
  return `${Number.isInteger(bhk) ? bhk : bhk.toFixed(1)} BHK`;
}

export function formatCompactNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return compact.format(value);
}

export function formatPct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
}

/** 2 hours ago · yesterday · 12 Dec */
export function relativeTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const diffMs = Date.now() - date.getTime();
  const minutes = Math.round(diffMs / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 7) return `${days}d ago`;
  if (days < 365) return date.toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
  return date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function dueLabel(value: string | null | undefined): { text: string; tone: "default" | "warning" | "danger" } {
  if (!value) return { text: "No due date", tone: "default" };
  const date = new Date(value);
  const diffDays = Math.round((date.getTime() - Date.now()) / 86400000);
  if (diffDays < 0) return { text: `Overdue by ${Math.abs(diffDays)}d`, tone: "danger" };
  if (diffDays === 0) return { text: "Due today", tone: "warning" };
  if (diffDays === 1) return { text: "Due tomorrow", tone: "warning" };
  if (diffDays <= 7) return { text: `Due in ${diffDays}d`, tone: "default" };
  return { text: formatDate(value), tone: "default" };
}

export function initials(name: string | null | undefined, fallback = "?"): string {
  if (!name) return fallback;
  const parts = name.trim().split(/\s+/).slice(0, 2);
  return parts.map((part) => part.charAt(0)).join("").toUpperCase() || fallback;
}

export function titleCase(value: string | null | undefined): string {
  if (!value) return "";
  return value
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export const PROPERTY_TYPE_LABELS: Record<string, string> = {
  flat: "Flat / Apartment",
  rowhouse: "Rowhouse",
  villa: "Villa",
  bungalow: "Bungalow",
  plot: "Residential Plot",
  land: "Land",
  agricultural_land: "Agricultural Land",
  shop: "Shop",
  office: "Office",
  showroom: "Showroom",
  warehouse: "Warehouse",
  industrial_shed: "Industrial Shed",
  pg: "PG / Hostel",
  other: "Other",
};

export const STATUS_TONE: Record<string, string> = {
  active: "green",
  draft: "muted",
  under_review: "amber",
  on_hold: "amber",
  sold: "blue",
  rented: "blue",
  expired: "muted",
  inactive: "muted",
  duplicate: "red",
  new: "brand",
  matching: "brand",
  shared: "blue",
  converted: "green",
  closed: "muted",
  open: "green",
  completed: "green",
  missed: "red",
  no_answer: "red",
  busy: "amber",
  connected: "green",
  interested: "green",
  not_interested: "muted",
  follow_up: "amber",
  suggested: "brand",
  rejected: "red",
  visited: "blue",
  high: "red",
  medium: "amber",
  low: "muted",
  resolved: "green",
  dismissed: "muted",
};

export function toneFor(value: string | null | undefined): string {
  if (!value) return "";
  return STATUS_TONE[value] || "";
}

export function statusLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return titleCase(value);
}

export function roleLabel(roles: string[] | null | undefined): string {
  if (!roles || roles.length === 0) return "Contact";
  return titleCase(roles[0]);
}

export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function scoreTone(score: number | null | undefined): string {
  if (!score) return "";
  if (score >= 75) return "green";
  if (score >= 55) return "amber";
  return "red";
}

export function qualityTone(score: number | null | undefined): string {
  if (score === null || score === undefined) return "muted";
  if (score >= 80) return "green";
  if (score >= 60) return "amber";
  return "red";
}

export function formatDuration(seconds: number | null | undefined): string {
  if (!seconds) return "—";
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return mins ? `${mins}m ${secs}s` : `${secs}s`;
}

export function pluralize(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : plural || `${singular}s`;
}

export function truncate(value: string | null | undefined, length = 90): string {
  if (!value) return "";
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

export function groupLabel(date: string | null | undefined): string {
  if (!date) return "Earlier";
  const value = new Date(date);
  const today = new Date();
  const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOfDay(today) - startOfDay(value)) / 86400000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  if (diffDays < 7) return "This week";
  return value.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}

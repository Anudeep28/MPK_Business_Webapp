/** Shared helpers for the intelligence pages (Requirements, Matches, Quality, Ask). */
import { formatBhk, formatINR, formatPriceShort, formatCompactNumber } from "../../lib/format";
import type { AskResponse, Match, PropertyMini, ReviewItem } from "../../lib/types";

/* ------------------------------------------------------------------ unknown */

export function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

export function textOrNull(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  return text ? text : null;
}

export function numberOrNull(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

export function listOfStrings(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => textOrNull(item)).filter((item): item is string => item !== null);
}

export function listOfNumbers(value: unknown): number[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => numberOrNull(item)).filter((item): item is number => item !== null);
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error) return error;
  return "Something went wrong";
}

export function parseNumberInput(raw: string): number | null {
  const cleaned = raw.replace(/[,\s₹]/g, "");
  if (!cleaned) return null;
  const value = Number(cleaned);
  return Number.isFinite(value) ? value : null;
}

/** "₹1.5 Cr" → 15000000. Understands Cr / L / lakh / crore / k suffixes. */
export function parseMoneyText(raw: string): number | null {
  const cleaned = raw.replace(/[,\s₹]/g, "").toLowerCase();
  if (!cleaned) return null;
  const match = /^([\d.]+)(cr|crore|l|lakh|lac|k)?$/.exec(cleaned);
  if (!match) {
    const plain = Number(cleaned);
    return Number.isFinite(plain) ? Math.round(plain) : null;
  }
  const base = Number(match[1]);
  if (!Number.isFinite(base)) return null;
  const unit = match[2] || "";
  if (unit === "cr" || unit === "crore") return Math.round(base * 1_00_00_000);
  if (unit === "l" || unit === "lakh" || unit === "lac") return Math.round(base * 1_00_000);
  if (unit === "k") return Math.round(base * 1_000);
  return Math.round(base);
}

/* ----------------------------------------------------------------- display */

export function budgetLabel(min: number | null | undefined, max: number | null | undefined): string {
  const hasMin = typeof min === "number" && min > 0;
  const hasMax = typeof max === "number" && max > 0;
  if (hasMin && hasMax) {
    if (min === max) return formatPriceShort(max);
    return `${formatPriceShort(min)} – ${formatPriceShort(max)}`;
  }
  if (hasMax) return `Up to ${formatPriceShort(max)}`;
  if (hasMin) return `From ${formatPriceShort(min)}`;
  return "Budget not set";
}

export function bhkLabel(values: number[] | null | undefined): string {
  if (!values || values.length === 0) return "Any BHK";
  return `${values.map((value) => (value >= 5 ? "5+" : Number.isInteger(value) ? String(value) : value.toFixed(1))).join(", ")} BHK`;
}

export function areaRangeLabel(min: number | null | undefined, max: number | null | undefined): string {
  const hasMin = typeof min === "number" && min > 0;
  const hasMax = typeof max === "number" && max > 0;
  if (hasMin && hasMax) return `${formatCompactNumber(min)} – ${formatCompactNumber(max)} sq ft`;
  if (hasMax) return `Up to ${formatCompactNumber(max)} sq ft`;
  if (hasMin) return `From ${formatCompactNumber(min)} sq ft`;
  return "No area preference";
}

export function intentLabel(intent: string | null | undefined): string {
  if (intent === "buy") return "Buy";
  if (intent === "rent") return "Rent";
  return "—";
}

export function intentTone(intent: string | null | undefined): string {
  return intent === "rent" ? "blue" : "brand";
}

export function urgencyLabel(urgency: string | null | undefined): string {
  switch (urgency) {
    case "immediate":
      return "Immediate";
    case "one_to_three_months":
      return "In 1–3 months";
    case "three_to_six_months":
      return "In 3–6 months";
    case "flexible":
      return "Flexible";
    default:
      return urgency ? urgency.replace(/_/g, " ") : "Not specified";
  }
}

export function urgencyTone(urgency: string | null | undefined): string {
  switch (urgency) {
    case "immediate":
      return "red";
    case "one_to_three_months":
      return "amber";
    case "three_to_six_months":
      return "blue";
    case "flexible":
      return "muted";
    default:
      return "";
  }
}

export function purposeLabel(purpose: string | null | undefined): string {
  switch (purpose) {
    case "self_use":
      return "Self use";
    case "investment":
      return "Investment";
    case "both":
      return "Self use / investment";
    default:
      return purpose ? purpose.replace(/_/g, " ") : "—";
  }
}

export function furnishingLabel(value: string | null | undefined): string {
  switch (value) {
    case "unfurnished":
      return "Unfurnished";
    case "semi_furnished":
      return "Semi-furnished";
    case "furnished":
      return "Furnished";
    default:
      return value ? value.replace(/_/g, " ") : "—";
  }
}

export function propertyTypeLabel(value: string | null | undefined): string {
  if (!value) return "Property";
  const labels: Record<string, string> = {
    flat: "Flat",
    rowhouse: "Rowhouse",
    villa: "Villa",
    bungalow: "Bungalow",
    plot: "Plot",
    land: "Land",
    agricultural_land: "Agri land",
    shop: "Shop",
    office: "Office",
    showroom: "Showroom",
    warehouse: "Warehouse",
    industrial_shed: "Industrial shed",
    pg: "PG",
    other: "Other",
  };
  return labels[value] || value.replace(/_/g, " ");
}

export function propertyTitle(property: PropertyMini | null | undefined): string {
  if (!property) return "Untitled listing";
  return property.title || property.code || `Property #${property.id}`;
}

export function propertyFacts(property: PropertyMini | null | undefined): string {
  if (!property) return "";
  const parts: string[] = [];
  if (property.bhk) parts.push(formatBhk(property.bhk));
  if (property.area_sqft) parts.push(`${formatCompactNumber(property.area_sqft)} sq ft`);
  if (property.property_type) parts.push(propertyTypeLabel(property.property_type));
  return parts.join(" · ");
}

export function bhkValuesLabel(values: number[] | null | undefined): string {
  if (!values || values.length === 0) return "Any BHK";
  return bhkLabel(values);
}

/* ----------------------------------------------------------------- matches */

export type MatchReason = { label: string; detail: string | null; impact: string | null };

export function matchReasons(match: Match | null | undefined): MatchReason[] {
  const raw = match?.reasons;
  if (!Array.isArray(raw)) return [];
  return raw
    .map((reason) => {
      const record = asRecord(reason);
      const label = textOrNull(record.label);
      if (!label) return null;
      return {
        label,
        detail: textOrNull(record.detail),
        impact: textOrNull(record.impact),
      };
    })
    .filter((reason): reason is MatchReason => reason !== null);
}

export function impactTone(impact: string | null | undefined): string {
  switch (impact) {
    case "positive":
      return "positive";
    case "negative":
    case "blocker":
      return "negative";
    default:
      return "neutral";
  }
}

export function scoreToneClass(score: number | null | undefined): string {
  if (score === null || score === undefined) return "muted";
  if (score >= 75) return "green";
  if (score >= 55) return "amber";
  return "red";
}

/** Dedupe similarity scores are 0..1 while match scores are 0..100 — normalise to percent. */
export function scorePercent(value: number | null | undefined): number | null {
  if (value === null || value === undefined || Number.isNaN(value)) return null;
  return value <= 1 ? Math.round(value * 1000) / 10 : Math.round(value * 10) / 10;
}

/* ----------------------------------------------------------------- quality */

/** Candidate properties for a duplicate review item, wherever the backend put them. */
export function reviewCandidates(item: ReviewItem | null | undefined): PropertyMini[] {
  if (!item) return [];
  if (Array.isArray(item.duplicate_properties) && item.duplicate_properties.length > 0) {
    return item.duplicate_properties;
  }
  const payload = asRecord(item.payload);
  const direct = [payload.candidate_properties, payload.properties, payload.candidates, payload.duplicates];
  for (const value of direct) {
    if (!Array.isArray(value)) continue;
    const candidates: PropertyMini[] = [];
    for (const entry of value) {
      const record = asRecord(entry);
      const source = asRecord(record.property);
      const id = numberOrNull(source.id ?? record.id);
      if (id === null) continue;
      candidates.push({
        id,
        code: textOrNull(source.code ?? record.code),
        title: textOrNull(source.title ?? record.title),
        transaction_type: textOrNull(source.transaction_type ?? record.transaction_type),
        property_type: textOrNull(source.property_type ?? record.property_type),
        locality: textOrNull(source.locality ?? record.locality),
        price_inr: numberOrNull(source.price_inr ?? record.price_inr),
        area_sqft: numberOrNull(source.area_sqft ?? record.area_sqft),
        bhk: numberOrNull(source.bhk ?? record.bhk),
        status: textOrNull(source.status ?? record.status),
      });
    }
    if (candidates.length > 0) return candidates;
  }
  return [];
}

export function reviewCandidateIds(item: ReviewItem | null | undefined): number[] {
  const fromProperties = reviewCandidates(item).map((property) => property.id);
  if (fromProperties.length > 0) return fromProperties;
  const payload = asRecord(item?.payload);
  for (const key of ["property_ids", "candidate_ids", "duplicate_ids", "merge_ids", "ids"]) {
    const ids = listOfNumbers(payload[key]);
    if (ids.length > 0) return ids;
  }
  return [];
}

export function reviewPayloadRows(item: ReviewItem | null | undefined): { key: string; value: string }[] {
  const payload = asRecord(item?.payload);
  const rows: { key: string; value: string }[] = [];
  for (const [key, value] of Object.entries(payload)) {
    if (value === null || value === undefined) continue;
    if (Array.isArray(value)) {
      const text = value
        .map((entry) => (typeof entry === "object" ? JSON.stringify(entry) : String(entry)))
        .join(", ");
      rows.push({ key, value: text });
    } else if (typeof value === "object") {
      rows.push({ key, value: JSON.stringify(value) });
    } else {
      rows.push({ key, value: String(value) });
    }
  }
  return rows;
}

export function entityHref(entityType: string | null | undefined, entityId: number | null | undefined): string | null {
  if (!entityType) return null;
  switch (entityType) {
    case "property":
      return "/properties";
    case "requirement":
      return "/requirements";
    case "contact":
      return "/inbox";
    case "match":
      return "/matches";
    case "review_item":
      return "/quality";
    default:
      return null;
  }
}

/** Overview trends may use ``added`` or ``listings`` depending on the backend build. */
export function normaliseTrendPoints(points: unknown): { label: string; added?: number; issues?: number }[] {
  if (!Array.isArray(points)) return [];
  const normalised: { label: string; added?: number; issues?: number }[] = [];
  points.forEach((raw, index) => {
    const record = asRecord(raw);
    const added = numberOrNull(record.added ?? record.listings ?? record.listings_added ?? record.created);
    const issues = numberOrNull(record.issues ?? record.findings ?? record.review_items);
    const label = textOrNull(record.label ?? record.date) ?? `Day ${index + 1}`;
    normalised.push({
      label,
      added: added !== null ? added : undefined,
      issues: issues !== null ? issues : undefined,
    });
  });
  return normalised;
}

/* -------------------------------------------------------------------- ask */

export type AskChartSpec = { kind: "bar" | "pie" | "line"; labelKey: string | null; valueKey: string };

export function askColumnNames(response: AskResponse): string[] {
  const declared = (response.columns || []).map((column) => column.name).filter(Boolean);
  if (declared.length > 0) return declared;
  const rows = response.rows || [];
  if (rows.length === 0) return [];
  const keys: string[] = [];
  for (const row of rows.slice(0, 25)) {
    for (const key of Object.keys(row)) {
      if (!keys.includes(key)) keys.push(key);
    }
  }
  return keys;
}

function isNumericValue(value: unknown): boolean {
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value === "string") {
    const trimmed = value.trim();
    return trimmed !== "" && !Number.isNaN(Number(trimmed));
  }
  return false;
}

/** Detect a usable label + numeric column pair and respect the hint when present. */
export function detectAskChart(
  response: Pick<AskResponse, "rows" | "columns" | "chart_hint">,
): AskChartSpec | null {
  const rows = (response.rows || []).filter((row) => row && typeof row === "object");
  if (rows.length < 2) return null;
  const columns = askColumnNames(response as AskResponse);
  if (columns.length < 1) return null;

  const valueScore = (key: string): number => {
    const values = rows.map((row) => row[key]).filter((value) => value !== null && value !== undefined);
    if (values.length === 0) return -1;
    const numeric = values.filter(isNumericValue).length;
    return numeric / values.length;
  };
  const numericKeys = columns
    .filter((key) => valueScore(key) >= 0.99)
    .filter((key) => !/id$|_id$/i.test(key));
  if (numericKeys.length === 0) return null;

  const explicit = (response.chart_hint || "").toLowerCase();
  const kind: "bar" | "pie" | "line" =
    explicit === "pie" || explicit === "line" || explicit === "bar" ? (explicit as "bar" | "pie" | "line") : "bar";

  const labelKeys = columns.filter((key) => valueScore(key) <= 0.2 && !numericKeys.includes(key));
  const labelKey = labelKeys.length > 0 ? labelKeys[0] : null;
  const valueKeyCandidate = numericKeys.find((key) => /count|total|number|qty|sum|avg|price|amount|rows/i.test(key));
  const valueKey = valueKeyCandidate || numericKeys[0];
  return { kind, labelKey, valueKey };
}

export function formatAskValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const lower = key.toLowerCase();
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    if (/price|amount|budget|inr|cost|revenue|salary|deposit/.test(lower)) return formatINR(value);
    if (/score|pct|percent/.test(lower)) return `${Math.round(value * 10) / 10}%`;
    if (/count|total|number|qty|sum/.test(lower)) return formatCompactNumber(value);
    return Number.isInteger(value) ? formatCompactNumber(value) : String(value);
  }
  const text = String(value);
  if (typeof value === "string" && /^-?\d+(\.\d+)?$/.test(text.trim())) {
    const numeric = Number(text);
    if (/price|amount|budget|inr|cost|revenue/.test(lower)) return formatINR(numeric);
    if (/score|pct|percent/.test(lower)) return `${Math.round(numeric * 10) / 10}%`;
  }
  return text;
}

/* --------------------------------------------------------------------- csv */

function csvCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  let text: string;
  if (typeof value === "object") {
    try {
      text = JSON.stringify(value);
    } catch {
      text = String(value);
    }
  } else {
    text = String(value);
  }
  return `"${text.replace(/"/g, '""')}"`;
}

export function downloadCsv(filename: string, columns: string[], rows: Record<string, unknown>[]): void {
  const header = columns.map(csvCell).join(",");
  const body = rows.map((row) => columns.map((column) => csvCell(row[column])).join(",")).join("\r\n");
  const blob = new Blob([`\uFEFF${header}\r\n${body}`], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function csvFilename(question: string): string {
  const slug = question
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48);
  return `mpk-ask-${slug || "results"}.csv`;
}

/* ------------------------------------------------------------- option lists */

export const REQUIREMENT_STATUSES: { value: string; label: string }[] = [
  { value: "new", label: "New" },
  { value: "matching", label: "Matching" },
  { value: "shared", label: "Shared" },
  { value: "converted", label: "Converted" },
  { value: "on_hold", label: "On hold" },
  { value: "closed", label: "Closed" },
];

export const REQUIREMENT_SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "-created_at", label: "Newest first" },
  { value: "created_at", label: "Oldest first" },
  { value: "-updated_at", label: "Recently updated" },
  { value: "-budget_max", label: "Budget: high to low" },
  { value: "budget_max", label: "Budget: low to high" },
  { value: "urgency", label: "Urgency" },
];

export const PROPERTY_TYPE_OPTIONS: { value: string; label: string }[] = [
  { value: "flat", label: "Flat / Apartment" },
  { value: "rowhouse", label: "Rowhouse" },
  { value: "villa", label: "Villa" },
  { value: "bungalow", label: "Bungalow" },
  { value: "plot", label: "Plot" },
  { value: "land", label: "Land" },
  { value: "shop", label: "Shop" },
  { value: "office", label: "Office" },
];

export const BHK_OPTIONS: { value: number; label: string }[] = [
  { value: 1, label: "1" },
  { value: 1.5, label: "1.5" },
  { value: 2, label: "2" },
  { value: 2.5, label: "2.5" },
  { value: 3, label: "3" },
  { value: 3.5, label: "3.5" },
  { value: 4, label: "4" },
  { value: 5, label: "5+" },
];

export const FURNISHING_OPTIONS: { value: string; label: string }[] = [
  { value: "unfurnished", label: "Unfurnished" },
  { value: "semi_furnished", label: "Semi-furnished" },
  { value: "furnished", label: "Furnished" },
];

export const URGENCY_OPTIONS: { value: string; label: string }[] = [
  { value: "immediate", label: "Immediate" },
  { value: "one_to_three_months", label: "In 1–3 months" },
  { value: "three_to_six_months", label: "In 3–6 months" },
  { value: "flexible", label: "Flexible" },
];

export const PURPOSE_OPTIONS: { value: string; label: string }[] = [
  { value: "self_use", label: "Self use" },
  { value: "investment", label: "Investment" },
  { value: "both", label: "Both" },
];

export const MIN_SCORE_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "Any score" },
  { value: "50", label: "50+" },
  { value: "65", label: "65+" },
  { value: "75", label: "75+" },
  { value: "85", label: "85+" },
];

export const MATCH_STATUS_TABS: { value: string; label: string }[] = [
  { value: "", label: "All" },
  { value: "suggested", label: "Suggested" },
  { value: "shared", label: "Shared" },
  { value: "interested", label: "Interested" },
  { value: "rejected", label: "Rejected" },
  { value: "visited", label: "Visited" },
];

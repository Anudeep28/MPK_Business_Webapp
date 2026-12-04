/** Shared helpers for the Properties screen: filters, form state and safe parsing. */
import { PROPERTY_TYPE_LABELS, formatPriceShort, titleCase } from "../../../lib/format";
import type { Property, PropertyListItem, PropertyOptions } from "../../../lib/types";
import { asNumber, asNumberArray, asRecord, asString, asStringArray } from "../inbox-utils";

/* ------------------------------------------------------------------ filters */

export type PropertyFilters = {
  q: string;
  transaction: "" | "sale" | "rent";
  property_type: string;
  status: string;
  locality: string;
  min_price: number | null;
  max_price: number | null;
  min_area: number | null;
  sort: string;
  page: number;
};

export const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "-created_at", label: "Newest first" },
  { value: "price_inr", label: "Price ↑ (low to high)" },
  { value: "-price_inr", label: "Price ↓ (high to low)" },
  { value: "-area_sqft", label: "Largest area" },
  { value: "-quality_score", label: "Best quality" },
];

export const DEFAULT_SORT = "-created_at";
export const PAGE_SIZE = 20;

export const SALE_PRICE_STEPS: { value: number; label: string }[] = [
  { value: 2_500_000, label: "₹25 L" },
  { value: 5_000_000, label: "₹50 L" },
  { value: 10_000_000, label: "₹1 Cr" },
  { value: 20_000_000, label: "₹2 Cr" },
];

export const RENT_PRICE_STEPS: { value: number; label: string }[] = [
  { value: 10_000, label: "₹10k / mo" },
  { value: 25_000, label: "₹25k / mo" },
  { value: 50_000, label: "₹50k / mo" },
  { value: 100_000, label: "₹1 L / mo" },
];

export function priceSteps(transaction: PropertyFilters["transaction"]) {
  return transaction === "rent" ? RENT_PRICE_STEPS : SALE_PRICE_STEPS;
}

function integerParam(value: string | null): number | null {
  if (!value) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

export function parseFilters(searchParams: URLSearchParams): PropertyFilters {
  const transactionRaw = searchParams.get("txn");
  const transaction: PropertyFilters["transaction"] =
    transactionRaw === "sale" || transactionRaw === "rent" ? transactionRaw : "";
  const sortRaw = searchParams.get("sort") || DEFAULT_SORT;
  const pageRaw = Number(searchParams.get("page") || "1");
  return {
    q: searchParams.get("q") || "",
    transaction,
    property_type: searchParams.get("type") || "",
    status: searchParams.get("status") || "",
    locality: searchParams.get("locality") || "",
    min_price: integerParam(searchParams.get("price_min")),
    max_price: integerParam(searchParams.get("price_max")),
    min_area: integerParam(searchParams.get("area_min")),
    sort: SORT_OPTIONS.some((option) => option.value === sortRaw) ? sortRaw : DEFAULT_SORT,
    page: Number.isFinite(pageRaw) && pageRaw >= 1 ? Math.floor(pageRaw) : 1,
  };
}

/** API query params for the list endpoint (empty values omitted by the client). */
export function listParams(filters: PropertyFilters): Record<string, string | number> {
  return {
    q: filters.q.trim(),
    transaction_type: filters.transaction,
    property_type: filters.property_type,
    status: filters.status,
    locality: filters.locality,
    min_price: filters.min_price ?? "",
    max_price: filters.max_price ?? "",
    min_area: filters.min_area ?? "",
    sort: filters.sort,
    page: filters.page,
    page_size: PAGE_SIZE,
  };
}

/** Subset supported by the CSV export endpoint. */
export function exportParams(filters: PropertyFilters): Record<string, string | number> {
  return {
    q: filters.q.trim(),
    transaction_type: filters.transaction,
    property_type: filters.property_type,
    status: filters.status,
    locality: filters.locality,
    min_price: filters.min_price ?? "",
    max_price: filters.max_price ?? "",
  };
}

export function hasActiveFilters(filters: PropertyFilters): boolean {
  return Boolean(
    filters.q.trim() ||
      filters.transaction ||
      filters.property_type ||
      filters.status ||
      filters.locality ||
      filters.min_price !== null ||
      filters.max_price !== null ||
      filters.min_area !== null ||
      filters.sort !== DEFAULT_SORT,
  );
}

/* ------------------------------------------------------------------- labels */

export function propertyTypeLabel(value: string | null | undefined, options?: PropertyOptions | null): string {
  if (!value) return "—";
  const fromOptions = options?.property_types?.find((option) => option.value === value);
  if (fromOptions) return fromOptions.label;
  return PROPERTY_TYPE_LABELS[value] || titleCase(value);
}

export function transactionLabel(value: string | null | undefined): string {
  if (value === "sale") return "Sale";
  if (value === "rent") return "Rent";
  return value ? titleCase(value) : "—";
}

export function pricePerSqft(property: Pick<Property, "price_inr" | "price_per_sqft" | "area_sqft">): number | null {
  if (property.price_per_sqft && Number.isFinite(property.price_per_sqft)) return property.price_per_sqft;
  if (property.price_inr && property.area_sqft && property.area_sqft > 0) {
    return Math.round(property.price_inr / property.area_sqft);
  }
  return null;
}

export function qualityColor(score: number | null | undefined): string {
  if (score === null || score === undefined) return "var(--border-strong)";
  if (score >= 80) return "var(--success)";
  if (score >= 60) return "var(--warn)";
  return "var(--danger)";
}

export function propertyTitle(property: Pick<Property, "title" | "code" | "id">): string {
  return property.title || property.code || `Property #${property.id}`;
}

/* --------------------------------------------------------------- form state */

export type PropertyFormState = {
  title: string;
  transaction_type: string;
  property_type: string;
  status: string;
  city: string;
  locality: string;
  pincode: string;
  address: string;
  landmark: string;
  area_input_value: string;
  area_input_unit: string;
  bhk: string;
  bathrooms: string;
  floor_no: string;
  total_floors: string;
  furnishing: string;
  age_years: string;
  availability: string;
  price_inr: string;
  deposit_inr: string;
  maintenance_inr: string;
  price_negotiable: string;
  rera_id: string;
  survey_number: string;
  cts_number: string;
  khata_number: string;
  land_use: string;
  title_clear: string;
  legal_notes: string;
  description: string;
  notes: string;
  amenities: string[];
};

export const AREA_UNITS = ["sqft", "sqm", "sqyd", "guntha", "acre", "hectare", "bigha", "cent"];

export const FURNISHING_OPTIONS = ["unfurnished", "semi_furnished", "furnished"];
export const AVAILABILITY_OPTIONS = ["ready", "under_construction", "available_now", "from_date"];
export const FALLBACK_STATUSES = ["active", "draft", "under_review", "on_hold", "sold", "rented", "expired", "inactive"];
export const FALLBACK_TRANSACTION_TYPES = ["sale", "rent"];

function text(value: string | null | undefined): string {
  return value === null || value === undefined ? "" : value;
}

function numberText(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

function boolText(value: boolean | null | undefined): string {
  return value === null || value === undefined ? "" : value ? "true" : "false";
}

export function emptyPropertyForm(city = "Pune"): PropertyFormState {
  return {
    title: "",
    transaction_type: "sale",
    property_type: "flat",
    status: "active",
    city,
    locality: "",
    pincode: "",
    address: "",
    landmark: "",
    area_input_value: "",
    area_input_unit: "sqft",
    bhk: "",
    bathrooms: "",
    floor_no: "",
    total_floors: "",
    furnishing: "",
    age_years: "",
    availability: "",
    price_inr: "",
    deposit_inr: "",
    maintenance_inr: "",
    price_negotiable: "",
    rera_id: "",
    survey_number: "",
    cts_number: "",
    khata_number: "",
    land_use: "",
    title_clear: "",
    legal_notes: "",
    description: "",
    notes: "",
    amenities: [],
  };
}

export function propertyToForm(property: Property | PropertyListItem | null | undefined, cityFallback = "Pune"): PropertyFormState {
  const base = emptyPropertyForm(property?.city || cityFallback);
  if (!property) return base;
  return {
    ...base,
    title: text(property.title),
    transaction_type: text(property.transaction_type) || "sale",
    property_type: text(property.property_type) || "flat",
    status: text(property.status) || "active",
    city: text(property.city) || cityFallback,
    locality: text(property.locality),
    pincode: text(property.pincode),
    address: text(property.address),
    landmark: text(property.landmark),
    area_input_value: numberText(property.area_input_value ?? property.area_sqft),
    area_input_unit: property.area_input_value !== null && property.area_input_unit ? property.area_input_unit : "sqft",
    bhk: numberText(property.bhk),
    bathrooms: numberText(property.bathrooms),
    floor_no: numberText(property.floor_no),
    total_floors: numberText(property.total_floors),
    furnishing: text(property.furnishing),
    age_years: numberText(property.age_years),
    availability: text(property.availability),
    price_inr: numberText(property.price_inr),
    deposit_inr: numberText(property.deposit_inr),
    maintenance_inr: numberText(property.maintenance_inr),
    price_negotiable: boolText(property.price_negotiable),
    rera_id: text(property.rera_id),
    survey_number: text(property.survey_number),
    cts_number: text(property.cts_number),
    khata_number: text(property.khata_number),
    land_use: text(property.land_use),
    title_clear: boolText(property.title_clear),
    legal_notes: text(property.legal_notes),
    description: text(property.description),
    notes: text(property.notes),
    amenities: Array.isArray(property.amenities) ? [...property.amenities] : [],
  };
}

function textOrNull(value: string): string | null {
  const trimmed = value.trim();
  return trimmed ? trimmed : null;
}

function intOrNull(value: string): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? Math.trunc(parsed) : null;
}

function floatOrNull(value: string): number | null {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function boolOrNull(value: string): boolean | null {
  if (value === "true") return true;
  if (value === "false") return false;
  return null;
}

/** Build a create/update payload. Update also sends explicit nulls to clear fields. */
export function buildPropertyPayload(form: PropertyFormState): Record<string, unknown> {
  return {
    title: textOrNull(form.title),
    description: textOrNull(form.description),
    transaction_type: form.transaction_type || "sale",
    property_type: form.property_type || "flat",
    status: form.status || "active",
    city: form.city.trim() || "Pune",
    locality: textOrNull(form.locality),
    pincode: textOrNull(form.pincode),
    address: textOrNull(form.address),
    landmark: textOrNull(form.landmark),
    area_input_value: floatOrNull(form.area_input_value),
    area_input_unit: form.area_input_unit || "sqft",
    bhk: floatOrNull(form.bhk),
    bathrooms: intOrNull(form.bathrooms),
    floor_no: intOrNull(form.floor_no),
    total_floors: intOrNull(form.total_floors),
    furnishing: textOrNull(form.furnishing),
    age_years: intOrNull(form.age_years),
    availability: textOrNull(form.availability),
    price_inr: intOrNull(form.price_inr),
    deposit_inr: intOrNull(form.deposit_inr),
    maintenance_inr: intOrNull(form.maintenance_inr),
    price_negotiable: boolOrNull(form.price_negotiable),
    rera_id: textOrNull(form.rera_id),
    survey_number: textOrNull(form.survey_number),
    cts_number: textOrNull(form.cts_number),
    khata_number: textOrNull(form.khata_number),
    land_use: textOrNull(form.land_use),
    title_clear: boolOrNull(form.title_clear),
    legal_notes: textOrNull(form.legal_notes),
    notes: textOrNull(form.notes),
    amenities: form.amenities,
  };
}

export type PropertyFormErrors = Partial<Record<keyof PropertyFormState | "area", string>>;

export function validatePropertyForm(form: PropertyFormState): PropertyFormErrors {
  const errors: PropertyFormErrors = {};
  const title = form.title.trim();
  const locality = form.locality.trim();
  if (!title) {
    if (!form.property_type) {
      errors.property_type = "Choose a property type when there is no title.";
    } else if (!locality) {
      errors.locality = "Add a title or a locality so the listing is identifiable.";
    }
  }
  const area = floatOrNull(form.area_input_value);
  if (area === null || area <= 0) {
    errors.area = "Enter an area greater than 0.";
  }
  const price = intOrNull(form.price_inr);
  if (form.transaction_type === "sale" && (price === null || price <= 0)) {
    errors.price_inr = "A sale price greater than 0 is required.";
  }
  if (form.transaction_type === "rent" && form.price_inr.trim() && (price === null || price <= 0)) {
    errors.price_inr = "Rent must be a number greater than 0 when provided.";
  }
  return errors;
}

/* ------------------------------------------------------------- match parsing */

export type PropertyMatchView = {
  id: number | null;
  score: number | null;
  requirementId: number | null;
  intent: string | null;
  localities: string[];
  budgetMax: number | null;
  budgetMin: number | null;
  bhk: number[];
  status: string | null;
};

export function parsePropertyMatch(raw: Record<string, unknown>): PropertyMatchView {
  const requirement = asRecord(raw.requirement);
  return {
    id: asNumber(raw.id),
    score: asNumber(raw.score),
    requirementId: asNumber(requirement.id) ?? asNumber(raw.requirement_id),
    intent: asString(requirement.intent),
    localities: asStringArray(requirement.localities),
    budgetMax: asNumber(requirement.budget_max) ?? asNumber(requirement.budget_max_inr),
    budgetMin: asNumber(requirement.budget_min) ?? asNumber(requirement.budget_min_inr),
    bhk: asNumberArray(requirement.bhk),
    status: asString(raw.status),
  };
}

export function matchBudgetLabel(match: PropertyMatchView): string {
  if (match.budgetMin && match.budgetMax) {
    return `${formatPriceShort(match.budgetMin)} – ${formatPriceShort(match.budgetMax)}`;
  }
  if (match.budgetMax) return `≤ ${formatPriceShort(match.budgetMax)}`;
  if (match.budgetMin) return `≥ ${formatPriceShort(match.budgetMin)}`;
  return "Budget not set";
}

/** Shared helpers for the Inbox screen: safe casts, labels and iconography. */
import { AudioLines, FileText, Image as ImageIcon, MapPin, MessageCircle, MessagesSquare, Mic, Phone, type LucideIcon } from "lucide-react";
import { PROPERTY_TYPE_LABELS, formatArea, formatPriceShort, titleCase } from "../../lib/format";
import type { ExtractionPayload } from "../../lib/types";

/* ------------------------------------------------------------------ states */

export type InboxTab = "all" | "unread" | "open" | "archived";

export const INBOX_TABS: { value: InboxTab; label: string }[] = [
  { value: "all", label: "All" },
  { value: "unread", label: "Unread" },
  { value: "open", label: "Open" },
  { value: "archived", label: "Archived" },
];

/* ------------------------------------------------------------- safe casts */

export function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function asString(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

export function asNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim().length > 0) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is string => typeof item === "string" && item.trim().length > 0);
}

export function asNumberArray(value: unknown): number[] {
  if (!Array.isArray(value)) return [];
  const out: number[] = [];
  for (const item of value) {
    const parsed = asNumber(item);
    if (parsed !== null) out.push(parsed);
  }
  return out;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : "Something went wrong";
}

/* ------------------------------------------------------------------ labels */

const CHANNELS: Record<string, { label: string; icon: LucideIcon; tone: string }> = {
  whatsapp: { label: "WhatsApp", icon: MessageCircle, tone: "green" },
  whatsapp_cloud: { label: "WhatsApp", icon: MessageCircle, tone: "green" },
  twilio: { label: "WhatsApp", icon: MessageCircle, tone: "green" },
  voice: { label: "Voice note", icon: Mic, tone: "accent" },
  voice_note: { label: "Voice note", icon: Mic, tone: "accent" },
  audio: { label: "Voice note", icon: AudioLines, tone: "accent" },
  call: { label: "Call", icon: Phone, tone: "blue" },
  phone: { label: "Call", icon: Phone, tone: "blue" },
  manual: { label: "Manual", icon: MessagesSquare, tone: "muted" },
  simulator: { label: "Test console", icon: MessagesSquare, tone: "muted" },
};

export type ChannelMeta = { label: string; icon: LucideIcon; tone: string };

export function channelMeta(channel: string | null | undefined): ChannelMeta {
  const key = (channel || "").trim().toLowerCase();
  return CHANNELS[key] || { label: key ? titleCase(key) : "Message", icon: MessagesSquare, tone: "muted" };
}

const INTENTS: Record<string, { label: string; tone: string }> = {
  property_offer: { label: "Property offer", tone: "accent" },
  requirement: { label: "Requirement", tone: "blue" },
  enquiry: { label: "Enquiry", tone: "brand" },
  general: { label: "General", tone: "muted" },
  spam: { label: "Spam", tone: "red" },
};

export function intentMeta(intent: string | null | undefined): { label: string; tone: string } {
  const key = (intent || "").trim().toLowerCase();
  if (!key) return { label: "Unclassified", tone: "muted" };
  return INTENTS[key] || { label: titleCase(key), tone: "muted" };
}

export function roleTone(role: string | null | undefined): string {
  switch ((role || "").toLowerCase()) {
    case "seller":
    case "landlord":
    case "owner":
      return "accent";
    case "buyer":
    case "tenant":
      return "blue";
    case "agent":
    case "broker":
      return "brand";
    default:
      return "muted";
  }
}

export function roleLabel(roles: string[] | null | undefined): string {
  if (!roles || roles.length === 0) return "Contact";
  return titleCase(roles[0]);
}

export function languageLabel(code: string | null | undefined): string | null {
  const key = (code || "").trim().toLowerCase();
  if (!key) return null;
  const labels: Record<string, string> = {
    en: "English",
    hi: "Hindi",
    mr: "Marathi",
    unknown: "Unknown",
  };
  return labels[key] || key.toUpperCase();
}

export function messageKindLabel(kind: string | null | undefined): string {
  const labels: Record<string, string> = {
    text: "Text",
    audio: "Voice note",
    image: "Photo",
    document: "Document",
    call: "Call",
    location: "Location",
    video: "Video",
    sticker: "Sticker",
  };
  const key = (kind || "").toLowerCase();
  return labels[key] || titleCase(key || "message");
}

export function kindIcon(kind: string | null | undefined): LucideIcon {
  switch ((kind || "").toLowerCase()) {
    case "audio":
      return AudioLines;
    case "image":
      return ImageIcon;
    case "document":
      return FileText;
    case "call":
      return Phone;
    case "location":
      return MapPin;
    default:
      return MessageCircle;
  }
}

/* ------------------------------------------------------------- extraction */

/** 0-100 regardless of whether the API sent 0..1 or 0..100. */
export function confidencePercent(value: number | null | undefined): number | null {
  if (value === null || value === undefined || Number.isNaN(value)) return null;
  const pct = value <= 1 ? value * 100 : value;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

/** Headline chips such as "2 BHK", "Kothadi", "₹1.25 Cr" from the parsed payload. */
export function extractionChips(payload: ExtractionPayload | null | undefined): string[] {
  if (!payload) return [];
  const chips: string[] = [];
  const property = asRecord(payload.property);
  const requirement = asRecord(payload.requirement);

  const propertyBhk = asNumber(property.bhk);
  if (propertyBhk) chips.push(`${Number.isInteger(propertyBhk) ? propertyBhk : propertyBhk.toFixed(1)} BHK`);
  const requirementBhk = asNumberArray(requirement.bhk);
  if (requirementBhk.length > 0) {
    chips.push(`${requirementBhk.map((value) => (Number.isInteger(value) ? value : value.toFixed(1))).join("/")} BHK wanted`);
  }

  const locality = asString(property.locality) || asStringArray(requirement.localities)[0];
  if (locality) chips.push(locality);
  const pincode = asString(property.pincode) || asStringArray(requirement.pincodes)[0];
  if (pincode) chips.push(pincode);

  const propertyType = asString(property.property_type) || asStringArray(requirement.property_types)[0];
  if (propertyType) chips.push(PROPERTY_TYPE_LABELS[propertyType] || titleCase(propertyType));

  const price = asNumber(property.price_inr);
  if (price) chips.push(formatPriceShort(price));
  const deposit = asNumber(property.deposit_inr);
  if (deposit) chips.push(`Deposit ${formatPriceShort(deposit)}`);
  const rent = asNumber(property.rent_inr);
  if (rent) chips.push(`Rent ${formatPriceShort(rent)}`);

  const budgetMax = asNumber(requirement.budget_max_inr) ?? asNumber(requirement.budget_max);
  if (budgetMax) chips.push(`Budget ≤ ${formatPriceShort(budgetMax)}`);
  const budgetMin = asNumber(requirement.budget_min_inr) ?? asNumber(requirement.budget_min);
  if (budgetMin) chips.push(`Budget ≥ ${formatPriceShort(budgetMin)}`);

  const area = asNumber(property.area_sqft);
  if (area) chips.push(formatArea(area));
  const requirementArea = asNumber(requirement.area_max_sqft);
  if (requirementArea) chips.push(`Up to ${formatArea(requirementArea)}`);

  const transaction = asString(property.transaction_type) || asString(requirement.intent);
  if (transaction) chips.push(titleCase(transaction === "buy" ? "buy" : transaction));

  const furnishing = asString(property.furnishing) || asString(requirement.furnishing);
  if (furnishing) chips.push(titleCase(furnishing));

  return Array.from(new Set(chips)).slice(0, 8);
}

/* ------------------------------------------------------------------- dates */

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/** Today · Yesterday · 12 Dec 2025 — used for message day separators. */
export function dayLabel(value: string | null | undefined): string {
  if (!value) return "Earlier";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Earlier";
  const diffDays = Math.round((startOfDay(new Date()) - startOfDay(date)) / 86_400_000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  return date.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function dayKey(value: string | null | undefined): string {
  if (!value) return "earlier";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "earlier";
  return `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
}

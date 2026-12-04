/** Shared building blocks for the intelligence pages. */
import { useId, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Check,
  ExternalLink,
  MapPin,
  Share2,
  ThumbsDown,
  ThumbsUp,
  UserRound,
  X,
} from "lucide-react";
import { api } from "../../lib/api";
import type { Match, PropertyMini, Requirement } from "../../lib/types";
import { formatArea, formatBhk, formatDate, formatINR, formatPct, relativeTime, statusLabel, toneFor } from "../../lib/format";
import { useAsync } from "../../lib/hooks";
import {
  Avatar,
  Badge,
  Button,
  Drawer,
  ErrorState,
  KV,
  LoadingBlock,
  Modal,
  useToast,
} from "../ui";
import {
  areaRangeLabel,
  budgetLabel,
  bhkValuesLabel,
  errorMessage,
  furnishingLabel,
  impactTone,
  intentLabel,
  intentTone,
  matchReasons,
  propertyFacts,
  propertyTitle,
  purposeLabel,
  urgencyLabel,
  urgencyTone,
  type MatchReason,
} from "./utils";
import "./intel.css";

/* ------------------------------------------------------------------ badges */

export function StatusBadge({ value, className = "" }: { value: string | null | undefined; className?: string }) {
  return (
    <Badge tone={toneFor(value)} className={className}>
      {statusLabel(value)}
    </Badge>
  );
}

/* -------------------------------------------------------------- pagination */

export function Pagination({
  page,
  pages,
  total,
  loading = false,
  onChange,
  unit = "items",
}: {
  page: number;
  pages: number;
  total: number;
  loading?: boolean;
  onChange: (page: number) => void;
  unit?: string;
}) {
  if (total <= 0) return null;
  const lastPage = Math.max(1, pages);
  return (
    <div className="intel-pagination">
      <span className="intel-page-info">
        {total.toLocaleString("en-IN")} {unit} · page {page} of {lastPage}
      </span>
      <div className="row gap-2">
        <Button size="sm" variant="outline" disabled={page <= 1 || loading} onClick={() => onChange(page - 1)}>
          Previous
        </Button>
        <Button size="sm" variant="outline" disabled={page >= lastPage || loading} onClick={() => onChange(page + 1)}>
          Next
        </Button>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------- chip UI */

export function ChipToggle({
  label,
  active,
  onToggle,
  disabled = false,
}: {
  label: ReactNode;
  active: boolean;
  onToggle: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={`chip ${active ? "active" : ""}`}
      aria-pressed={active}
      disabled={disabled}
      onClick={onToggle}
      style={disabled ? { opacity: 0.55, cursor: "not-allowed" } : undefined}
    >
      {active ? <Check size={12} /> : null}
      {label}
    </button>
  );
}

export function TagInput({
  values,
  onChange,
  suggestions = [],
  placeholder = "Type and press Enter",
  ariaLabel = "Add value",
}: {
  values: string[];
  onChange: (values: string[]) => void;
  suggestions?: string[];
  placeholder?: string;
  ariaLabel?: string;
}) {
  const [draft, setDraft] = useState("");
  const listId = useId();

  const add = () => {
    const value = draft.trim();
    if (!value) return;
    if (!values.some((existing) => existing.toLowerCase() === value.toLowerCase())) {
      onChange([...values, value]);
    }
    setDraft("");
  };

  return (
    <div>
      {values.length > 0 ? (
        <div className="row wrap gap-2" style={{ marginBottom: 8 }}>
          {values.map((value) => (
            <span key={value} className="chip chip-sm" style={{ cursor: "default" }}>
              {value}
              <button
                type="button"
                className="intel-link-btn"
                aria-label={`Remove ${value}`}
                onClick={() => onChange(values.filter((item) => item !== value))}
                style={{ marginLeft: 2, color: "inherit", display: "inline-flex" }}
              >
                <X size={11} />
              </button>
            </span>
          ))}
        </div>
      ) : null}
      <div className="row" style={{ gap: 6 }}>
        <input
          className="input"
          list={listId}
          value={draft}
          placeholder={placeholder}
          aria-label={ariaLabel}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === ",") {
              event.preventDefault();
              add();
            } else if (event.key === "Backspace" && !draft && values.length > 0) {
              onChange(values.slice(0, -1));
            }
          }}
        />
        <datalist id={listId}>
          {suggestions.map((suggestion) => (
            <option key={suggestion} value={suggestion} />
          ))}
        </datalist>
        <Button size="sm" variant="outline" onClick={add} disabled={!draft.trim()}>
          Add
        </Button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- reasons */

export function ReasonTags({ reasons, max = 6 }: { reasons: MatchReason[]; max?: number }) {
  if (reasons.length === 0) return <span className="xs muted">No explanation captured for this match.</span>;
  const visible = reasons.slice(0, max);
  return (
    <div className="reason-list">
      {visible.map((reason, index) => (
        <span
          key={`${reason.label}-${index}`}
          className={`reason-tag intel-impact-${impactTone(reason.impact)}`}
          title={reason.detail || undefined}
        >
          {reason.label}
        </span>
      ))}
      {reasons.length > max ? <span className="reason-tag">+{reasons.length - max} more</span> : null}
    </div>
  );
}

export function ReasonDetails({ reasons }: { reasons: MatchReason[] }) {
  if (reasons.length === 0) return <div className="xs muted">No explanation captured for this match.</div>;
  return (
    <div className="intel-reason-details">
      {reasons.map((reason, index) => (
        <div key={`${reason.label}-${index}`} className="intel-reason-row">
          <span className={`intel-reason-label intel-impact-${impactTone(reason.impact)}`} style={{ background: "transparent", border: 0, padding: 0 }}>
            {reason.label}
          </span>
          <span className="intel-reason-detail">{reason.detail || "—"}</span>
        </div>
      ))}
    </div>
  );
}

/* ---------------------------------------------------------- match actions */

export function MatchActions({
  match,
  onChanged,
  onShare,
}: {
  match: Match;
  onChanged: () => void | Promise<void>;
  onShare?: () => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);

  const updateStatus = async (status: string) => {
    if (match.status === status || busy) return;
    setBusy(status);
    try {
      await api.matches.update(match.id, { status });
      toast.success(`Match marked ${statusLabel(status).toLowerCase()}.`);
      await onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const share = async () => {
    if (busy) return;
    setBusy("share");
    try {
      await api.matches.share(match.id);
      toast.success("Match marked as shared. Buyer replies are handled in Inbox when AI replies are enabled.");
      await onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="row wrap gap-2">
      {onShare ? (
        <Button size="sm" variant="primary" icon={<Share2 size={13} />} onClick={onShare} disabled={busy !== null}>
          Share with buyer
        </Button>
      ) : (
        <Button size="sm" variant="primary" icon={<Share2 size={13} />} onClick={share} loading={busy === "share"}>
          Share with buyer
        </Button>
      )}
      <Button
        size="sm"
        variant={match.status === "interested" ? "primary" : "outline"}
        icon={<ThumbsUp size={13} />}
        loading={busy === "interested"}
        disabled={busy !== null && busy !== "interested"}
        onClick={() => updateStatus("interested")}
      >
        Interested
      </Button>
      <Button
        size="sm"
        variant={match.status === "rejected" ? "danger" : "outline"}
        icon={<ThumbsDown size={13} />}
        loading={busy === "rejected"}
        disabled={busy !== null && busy !== "rejected"}
        onClick={() => updateStatus("rejected")}
      >
        Rejected
      </Button>
      <Button
        size="sm"
        variant={match.status === "visited" ? "primary" : "outline"}
        icon={<Check size={13} />}
        loading={busy === "visited"}
        disabled={busy !== null && busy !== "visited"}
        onClick={() => updateStatus("visited")}
      >
        Visited
      </Button>
      {match.shared_at ? <span className="xs muted intel-shared-note">Shared {relativeTime(match.shared_at)}</span> : null}
    </div>
  );
}

/* ------------------------------------------------------------------- sql */

const SQL_KEYWORDS = new Set(
  (
    "SELECT FROM WHERE GROUP BY ORDER LIMIT OFFSET JOIN LEFT RIGHT INNER OUTER FULL CROSS ON AS AND OR NOT IN IS " +
    "NULL LIKE ILIKE BETWEEN CASE WHEN THEN ELSE END WITH UNION ALL DISTINCT HAVING ASC DESC COUNT SUM AVG MIN MAX " +
    "COALESCE CAST DATE DATETIME NOW INTERVAL EXISTS OVER PARTITION ROWS ROW_NUMBER RANK DENSE_RANK STRFTIME " +
    "ROUND ABS UPPER LOWER TRIM SUBSTR LENGTH EXTRACT YEAR MONTH DAY"
  ).split(" "),
);

const SQL_SPLIT = /(\b[A-Za-z_]+\b)/g;

/** Lightweight SQL token colouring without dangerouslySetInnerHTML. */
export function SqlBlock({ sql }: { sql: string }) {
  if (!sql) return <div className="small muted">No SQL was generated.</div>;
  const parts = sql.split(SQL_SPLIT);
  return (
    <pre className="sql-block" aria-label="Generated SQL">
      {parts.map((part, index) =>
        SQL_KEYWORDS.has(part.toUpperCase()) ? (
          <span key={index} className="kw">
            {part}
          </span>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </pre>
  );
}

/* -------------------------------------------------------- peek drawers */

export function PropertyPeekDrawer({ propertyId, onClose }: { propertyId: number | null; onClose: () => void }) {
  const state = useAsync(async () => (propertyId === null ? null : api.properties.get(propertyId)), [propertyId]);
  const detail = state.data && state.data.id === propertyId ? state.data : null;
  return (
    <Drawer
      open={propertyId !== null}
      onClose={onClose}
      title={detail ? propertyTitle(detail) : "Listing"}
      sub={detail ? [detail.code, detail.locality].filter(Boolean).join(" · ") : "Loading listing details…"}
      footer={
        <div className="row" style={{ marginLeft: "auto" }}>
          <Link to="/properties" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
            <ExternalLink size={13} /> Open Properties
          </Link>
          <Button size="sm" variant="ghost" onClick={onClose}>
            Close
          </Button>
        </div>
      }
    >
      {state.loading ? (
        <LoadingBlock label="Loading listing…" />
      ) : state.error ? (
        <ErrorState message={state.error} onRetry={state.reload} />
      ) : detail ? (
        <div>
          <div className="row wrap gap-2" style={{ marginBottom: 12 }}>
            <Badge tone={detail.transaction_type === "rent" ? "blue" : "brand"}>{statusLabel(detail.transaction_type)}</Badge>
            <StatusBadge value={detail.status} />
            {detail.property_type ? <Badge tone="muted">{detail.property_type.replace(/_/g, " ")}</Badge> : null}
            {detail.verified ? <Badge tone="green">Verified</Badge> : <Badge tone="amber">Unverified</Badge>}
          </div>
          <div className="row" style={{ alignItems: "flex-start", gap: 8 }}>
            <div className="intel-icon-box">
              <MapPin size={16} />
            </div>
            <div>
              <div className="strong">{detail.locality || "Locality not set"}</div>
              <div className="small muted">
                {[detail.address, detail.pincode].filter(Boolean).join(", ") || detail.city || "Pune"}
              </div>
            </div>
          </div>
          <div className="grid g-2 mt-4">
            <div>
              <KV label="Price" value={formatINR(detail.price_inr)} />
              <KV label="Price / sq ft" value={detail.price_per_sqft ? formatINR(Math.round(detail.price_per_sqft)) : "—"} />
              <KV label="Area" value={formatArea(detail.area_sqft, detail.area_input_value, detail.area_input_unit)} />
              <KV label="BHK" value={formatBhk(detail.bhk)} />
              <KV label="Furnishing" value={furnishingLabel(detail.furnishing)} />
            </div>
            <div>
              <KV label="Floor" value={detail.floor_text || (detail.floor_no !== null ? String(detail.floor_no) : "—")} />
              <KV label="Age" value={detail.age_years !== null ? `${detail.age_years} yrs` : "—"} />
              <KV label="Possession" value={detail.possession_date ? formatDate(detail.possession_date) : "—"} />
              <KV label="Source" value={detail.source_label || detail.source_channel || "—"} />
              <KV label="Quality" value={detail.quality_score !== null ? formatPct(detail.quality_score) : "—"} />
            </div>
          </div>
          {detail.description ? (
            <div className="mt-4">
              <div className="intel-match-label">Description</div>
              <p className="small" style={{ color: "var(--ink-2)" }}>
                {detail.description}
              </p>
            </div>
          ) : null}
          {detail.issues.length > 0 ? (
            <div className="intel-note warn mt-4">
              <AlertTriangle size={14} />
              <div>{detail.issues.join(" · ")}</div>
            </div>
          ) : null}
          <div className="xs muted mt-4">Last seen {relativeTime(detail.last_seen_at || detail.updated_at)}</div>
        </div>
      ) : null}
    </Drawer>
  );
}

export function RequirementPeekDrawer({ requirementId, onClose }: { requirementId: number | null; onClose: () => void }) {
  const state = useAsync(async () => (requirementId === null ? null : api.requirements.get(requirementId)), [requirementId]);
  const requirement: Requirement | null =
    state.data && state.data.id === requirementId ? state.data : null;
  return (
    <Drawer
      open={requirementId !== null}
      onClose={onClose}
      title={requirement?.contact_name || (requirement ? `Requirement #${requirement.id}` : "Requirement")}
      sub={requirement ? `${intentLabel(requirement.intent)} · ${statusLabel(requirement.status)}` : "Loading requirement…"}
      footer={
        <div className="row" style={{ marginLeft: "auto" }}>
          <Link to="/requirements" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
            <ExternalLink size={13} /> Open Requirements
          </Link>
          <Button size="sm" variant="ghost" onClick={onClose}>
            Close
          </Button>
        </div>
      }
    >
      {state.loading ? (
        <LoadingBlock label="Loading requirement…" />
      ) : state.error ? (
        <ErrorState message={state.error} onRetry={state.reload} />
      ) : requirement ? (
        <div>
          <div className="intel-contact-card">
            <Avatar name={requirement.contact_name} />
            <div className="intel-contact-main">
              <div className="strong">{requirement.contact_name || "No contact linked"}</div>
              <div className="small muted">{requirement.contact_phone || "No phone on file"}</div>
            </div>
            <Link to="/inbox" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
              Inbox
            </Link>
          </div>
          <div className="row wrap gap-2 mt-4">
            <Badge tone={intentTone(requirement.intent)}>{intentLabel(requirement.intent)}</Badge>
            <StatusBadge value={requirement.status} />
            {requirement.urgency ? (
              <Badge tone={urgencyTone(requirement.urgency)}>{urgencyLabel(requirement.urgency)}</Badge>
            ) : null}
          </div>
          <div className="grid g-2 mt-4">
            <div>
              <KV label="Budget" value={budgetLabel(requirement.budget_min, requirement.budget_max)} />
              <KV label="Area" value={areaRangeLabel(requirement.area_min_sqft, requirement.area_max_sqft)} />
              <KV label="BHK" value={bhkValuesLabel(requirement.bhk)} />
              <KV label="Furnishing" value={furnishingLabel(requirement.furnishing)} />
            </div>
            <div>
              <KV label="Purpose" value={purposeLabel(requirement.purpose)} />
              <KV label="Possession by" value={requirement.possession_by ? formatDate(requirement.possession_by) : "—"} />
              <KV label="Localities" value={requirement.localities.length ? requirement.localities.join(", ") : "Any"} />
              <KV label="Matches" value={String(requirement.match_count)} />
            </div>
          </div>
          {requirement.notes ? (
            <div className="mt-4">
              <div className="intel-match-label">Notes</div>
              <p className="small" style={{ color: "var(--ink-2)" }}>
                {requirement.notes}
              </p>
            </div>
          ) : null}
          <div className="xs muted mt-4">Updated {relativeTime(requirement.updated_at)}</div>
        </div>
      ) : null}
    </Drawer>
  );
}

/* ------------------------------------------------------------- confirm */

export function ConfirmModal({
  open,
  title,
  sub,
  confirmLabel = "Confirm",
  confirmTone = "danger",
  loading = false,
  onConfirm,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  sub?: string;
  confirmLabel?: string;
  confirmTone?: "danger" | "primary";
  loading?: boolean;
  onConfirm: () => void;
  onClose: () => void;
  children?: ReactNode;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      sub={sub}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            Cancel
          </Button>
          <Button variant={confirmTone} onClick={onConfirm} loading={loading}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      {children ?? <p className="small muted">This action cannot be undone.</p>}
    </Modal>
  );
}

/* ------------------------------------------------------------- misc */

export function ContactLine({ name, phone }: { name: string | null | undefined; phone: string | null | undefined }) {
  return (
    <div className="row" style={{ gap: 9, minWidth: 0 }}>
      <Avatar name={name} size="sm" />
      <div style={{ minWidth: 0 }}>
        <div className="cell-main truncate">{name || "Unknown contact"}</div>
        <div className="cell-sub mono truncate">{phone || "No phone"}</div>
      </div>
    </div>
  );
}

export function MiniPropertyRow({ property, right }: { property: PropertyMini; right?: ReactNode }) {
  return (
    <div className="row-between intel-mini-prop">
      <div style={{ minWidth: 0 }}>
        <div className="intel-mini-prop-title">{propertyTitle(property)}</div>
        <div className="intel-mini-prop-meta">
          {[
            property.locality,
            property.bhk ? formatBhk(property.bhk) : null,
            property.area_sqft ? `${Math.round(property.area_sqft)} sq ft` : null,
            property.price_inr ? formatINR(property.price_inr) : null,
          ]
            .filter(Boolean)
            .join(" · ") || propertyFacts(property)}
        </div>
      </div>
      {right ? <div style={{ flex: "none" }}>{right}</div> : null}
    </div>
  );
}

export function UserIcon() {
  return <UserRound size={14} />;
}

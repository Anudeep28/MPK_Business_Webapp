/** Dashboard widgets composed from the shared ui primitives. */
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Archive,
  Bell,
  Building2,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  Copy,
  Gauge,
  Handshake,
  MessageSquare,
  Phone,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  UploadCloud,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { ActionItem, ActivityItem, Kpi, QualitySnapshot } from "../../lib/types";
import {
  formatCompactNumber,
  formatPriceShort,
  relativeTime,
  scoreTone,
  titleCase,
} from "../../lib/format";
import { Badge, Card, CardHeader, EmptyState, ProgressBar, ScoreRing, Skeleton } from "../ui";
import { asRecord } from "./helpers";

/* --------------------------------------------------------------------- kpis */

function toneColor(tone: string): string {
  switch (tone) {
    case "danger":
      return "var(--danger)";
    case "warning":
      return "var(--warn)";
    case "positive":
      return "var(--brand)";
    default:
      return "var(--muted)";
  }
}

function kpiIcon(key: string): LucideIcon {
  const normalized = key.toLowerCase();
  if (normalized.includes("match")) return Handshake;
  if (normalized.includes("requirement") || normalized.includes("buyer") || normalized.includes("demand")) return Target;
  if (normalized.includes("propert") || normalized.includes("listing") || normalized.includes("inventory")) return Building2;
  if (normalized.includes("contact") || normalized.includes("lead")) return Users;
  if (normalized.includes("message") || normalized.includes("whatsapp") || normalized.includes("chat")) return MessageSquare;
  if (normalized.includes("call")) return Phone;
  if (normalized.includes("ai") || normalized.includes("processed")) return Sparkles;
  if (normalized.includes("quality") || normalized.includes("review")) return ShieldCheck;
  if (normalized.includes("task")) return ClipboardList;
  if (normalized.includes("import")) return UploadCloud;
  return Gauge;
}

export function KpiGrid({ kpis, loading = false }: { kpis: Kpi[]; loading?: boolean }) {
  if (loading) {
    return (
      <div className="kpi-grid">
        {Array.from({ length: 4 }).map((_, index) => (
          <div className="kpi" key={index}>
            <Skeleton height={11} width="55%" />
            <Skeleton height={28} width="62%" style={{ marginTop: 12 }} />
            <Skeleton height={10} width="80%" style={{ marginTop: 12 }} />
          </div>
        ))}
      </div>
    );
  }

  if (kpis.length === 0) {
    return (
      <Card>
        <EmptyState
          icon={Gauge}
          title="No metrics yet"
          description="KPIs appear as soon as the database has properties, requirements, messages or review items."
        />
      </Card>
    );
  }

  return (
    <div className="kpi-grid">
      {kpis.map((kpi) => (
        <KpiCard key={kpi.key} kpi={kpi} />
      ))}
    </div>
  );
}

function KpiCard({ kpi }: { kpi: Kpi }) {
  const Icon = kpiIcon(kpi.key);
  const delta = typeof kpi.delta_pct === "number" && Number.isFinite(kpi.delta_pct) ? kpi.delta_pct : null;
  const toneClass = ["warning", "danger", "positive"].includes(kpi.tone) ? `tone-${kpi.tone}` : "";

  return (
    <div className={`kpi ${toneClass}`}>
      <div className="row-between" style={{ alignItems: "flex-start" }}>
        <span className="kpi-label">{kpi.label}</span>
        <span style={{ color: toneColor(kpi.tone), display: "inline-flex" }}>
          <Icon size={17} />
        </span>
      </div>
      <div className="kpi-value">
        {formatCompactNumber(kpi.value)}
        {kpi.suffix ? (
          <span style={{ fontSize: 14, fontWeight: 600, marginLeft: 4, letterSpacing: 0 }}>{kpi.suffix}</span>
        ) : null}
      </div>
      <div className="row wrap" style={{ gap: 6, marginTop: 7 }}>
        {delta !== null && delta !== 0 ? (
          <span className={`kpi-delta ${delta > 0 ? "up" : "down"}`}>
            {delta > 0 ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
            {Math.abs(delta).toFixed(1)}%
          </span>
        ) : null}
        {kpi.hint ? (
          <span className="kpi-hint" style={{ marginTop: 0 }}>
            {kpi.hint}
          </span>
        ) : null}
      </div>
    </div>
  );
}

/* -------------------------------------------------------- attention actions */

function actionIcon(key: string): LucideIcon {
  const normalized = key.toLowerCase();
  if (normalized.includes("duplicate")) return Copy;
  if (normalized.includes("review") || normalized.includes("integrity") || normalized.includes("quality")) {
    return ShieldAlert;
  }
  if (normalized.includes("task") || normalized.includes("follow")) return ClipboardList;
  if (normalized.includes("stale") || normalized.includes("archive") || normalized.includes("expired")) return Archive;
  if (normalized.includes("call")) return Phone;
  if (normalized.includes("message") || normalized.includes("reply") || normalized.includes("inbox")) return MessageSquare;
  if (normalized.includes("verify") || normalized.includes("unverified")) return ShieldCheck;
  return AlertTriangle;
}

/** The backend may point at routes this shell does not have yet (e.g. /tasks). */
function safeActionHref(href: string | null): string | null {
  if (!href) return null;
  const path = href.split("?")[0].replace(/\/+$/, "") || "/";
  const known = ["/", "/inbox", "/properties", "/requirements", "/matches", "/quality", "/ask", "/simulator", "/imports", "/tasks", "/settings"];
  if (known.includes(path)) return href;
  return "/inbox";
}

export function AttentionCard({ actions }: { actions: ActionItem[] }) {
  const total = actions.reduce((sum, action) => sum + (action.count || 0), 0);
  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <Bell size={15} style={{ color: "var(--muted)" }} />
            Needs your attention
          </span>
        }
        sub={actions.length ? `${total} item${total === 1 ? "" : "s"} across ${actions.length} categor${actions.length === 1 ? "y" : "ies"}` : "Nothing pending"}
      />
      {actions.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title="You're all caught up"
          description="Unread messages, duplicate reviews and follow-ups will show up here."
        />
      ) : (
        <div style={{ padding: "4px 10px" }}>
          {actions.map((action) => {
            const Icon = actionIcon(action.key);
            const href = safeActionHref(action.href);
            const badgeTone = action.tone === "danger" ? "red" : action.tone === "warning" ? "amber" : "brand";
            const row = (
              <>
                <span className="integration-icon" style={{ color: toneColor(action.tone) }}>
                  <Icon size={16} />
                </span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="row" style={{ gap: 8 }}>
                    <span className="small strong truncate">{action.title}</span>
                    <Badge tone={badgeTone}>{action.count}</Badge>
                  </div>
                  {action.detail ? <div className="xs muted truncate">{action.detail}</div> : null}
                </div>
                <ChevronRight size={15} style={{ color: "var(--muted)", flex: "none" }} />
              </>
            );
            return href ? (
              <Link
                key={action.key}
                to={href}
                className="list-row"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                {row}
              </Link>
            ) : (
              <div key={action.key} className="list-row">
                {row}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/* ----------------------------------------------------------- quality card */

function progressTone(value: number): string {
  if (value >= 80) return "var(--success)";
  if (value >= 60) return "var(--warn)";
  return "var(--danger)";
}

export function QualitySnapshotCard({ snapshot }: { snapshot: QualitySnapshot | null }) {
  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <ShieldCheck size={15} style={{ color: "var(--muted)" }} />
            Data quality
          </span>
        }
        actions={
          <Link to="/quality" className="small">
            Open
          </Link>
        }
      />
      {!snapshot ? (
        <EmptyState
          icon={ShieldCheck}
          title="No quality score yet"
          description="Run a quality scan to score completeness, validity, uniqueness and freshness."
          action={
            <Link to="/quality" className="btn btn-outline btn-sm">
              Open data quality
            </Link>
          }
        />
      ) : (
        <div className="card-body">
          <div className="row" style={{ gap: 16, alignItems: "center" }}>
            <ScoreRing score={snapshot.score} />
            <div style={{ flex: 1, minWidth: 0, display: "grid", gap: 9 }}>
              {(
                [
                  ["Completeness", snapshot.completeness],
                  ["Validity", snapshot.validity],
                  ["Uniqueness", snapshot.uniqueness],
                  ["Freshness", snapshot.freshness],
                ] as [string, number][]
              ).map(([label, value]) => (
                <div key={label}>
                  <div className="row-between" style={{ gap: 8 }}>
                    <span className="xs muted">{label}</span>
                    <span className="xs strong num">{Math.round(value)}%</span>
                  </div>
                  <ProgressBar value={value} tone={progressTone(value)} />
                </div>
              ))}
            </div>
          </div>
          <div className="divider" />
          <div className="row wrap" style={{ gap: 6 }}>
            <Badge tone={snapshot.duplicates_open > 0 ? "red" : "muted"} dot>
              {snapshot.duplicates_open} duplicate{snapshot.duplicates_open === 1 ? "" : "s"}
            </Badge>
            <Badge tone={snapshot.integrity_open > 0 ? "amber" : "muted"}>
              {snapshot.integrity_open} issue{snapshot.integrity_open === 1 ? "" : "s"}
            </Badge>
            <Badge tone="muted">
              {snapshot.unverified} unverified
            </Badge>
          </div>
          <div className="xs muted mt-2">
            {snapshot.total_properties} properties · last scan{" "}
            {snapshot.last_run_at ? relativeTime(snapshot.last_run_at) : "never"}
          </div>
          <div className="mt-2">
            <Link to="/quality" className="small">
              Review data quality →
            </Link>
          </div>
        </div>
      )}
    </Card>
  );
}

/* --------------------------------------------------------- recent activity */

function activityIcon(kind: string): LucideIcon {
  const normalized = (kind || "").toLowerCase();
  if (normalized.includes("message") || normalized.includes("whatsapp") || normalized.includes("chat")) return MessageSquare;
  if (normalized.includes("call")) return Phone;
  if (normalized.includes("propert") || normalized.includes("listing")) return Building2;
  if (normalized.includes("requirement") || normalized.includes("buyer")) return Target;
  if (normalized.includes("match")) return Handshake;
  if (
    normalized.includes("review") ||
    normalized.includes("quality") ||
    normalized.includes("duplicate") ||
    normalized.includes("integrity")
  ) {
    return ShieldAlert;
  }
  if (normalized.includes("contact")) return Users;
  if (normalized.includes("extraction") || normalized.includes("ai")) return Sparkles;
  if (normalized.includes("import")) return UploadCloud;
  if (normalized.includes("task")) return ClipboardList;
  return Activity;
}

function activityHref(item: ActivityItem): string | null {
  const refType = (item.ref_type || "").toLowerCase();
  if (!refType) return null;
  if (["message", "conversation", "call", "inbox", "whatsapp"].some((token) => refType.includes(token))) {
    if (refType.includes("conversation") && item.ref_id !== null) return `/inbox/${item.ref_id}`;
    return "/inbox";
  }
  if (refType.includes("extraction")) return "/inbox";
  if (["review", "quality", "duplicate", "integrity"].some((token) => refType.includes(token))) return "/quality";
  if (refType.includes("property")) return "/properties";
  if (refType.includes("requirement")) return "/requirements";
  if (refType.includes("match")) return "/matches";
  if (refType.includes("contact")) return "/inbox";
  return null;
}

export function RecentActivityCard({ items }: { items: ActivityItem[] }) {
  const shown = items.slice(0, 8);
  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <Activity size={15} style={{ color: "var(--muted)" }} />
            Recent activity
          </span>
        }
        sub={items.length > 8 ? `Showing 8 of ${items.length}` : undefined}
        actions={
          items.length ? (
            <Link to="/inbox" className="small">
              View all →
            </Link>
          ) : undefined
        }
      />
      {shown.length === 0 ? (
        <EmptyState
          icon={Activity}
          title="No activity yet"
          description="Incoming messages, calls, listings and review items will appear here."
        />
      ) : (
        <div style={{ padding: "4px 10px" }}>
          {shown.map((item, index) => {
            const Icon = activityIcon(item.kind);
            const href = activityHref(item);
            const content = (
              <div className="row" style={{ gap: 10, minWidth: 0, flex: 1 }}>
                <span className="integration-icon" style={{ width: 30, height: 30 }}>
                  <Icon size={15} />
                </span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="small strong truncate">{item.title}</div>
                  {item.subtitle ? <div className="xs muted truncate">{item.subtitle}</div> : null}
                </div>
                <div className="col" style={{ alignItems: "flex-end", gap: 2, flex: "none" }}>
                  {item.badge ? <Badge tone="muted">{titleCase(item.badge)}</Badge> : null}
                  <span className="xs muted nowrap">{relativeTime(item.timestamp)}</span>
                </div>
              </div>
            );
            return href ? (
              <Link
                key={`${item.kind}-${item.ref_type ?? "x"}-${item.ref_id ?? index}-${index}`}
                to={href}
                className="list-row"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                {content}
              </Link>
            ) : (
              <div key={`${item.kind}-${index}`} className="list-row">
                {content}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------- top matches */

type TopMatchRow = {
  key: string;
  score: number | null;
  propertyLabel: string;
  propertyMeta: string;
  requirementLabel: string;
};

function readString(record: Record<string, unknown>, keys: string[]): string {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
  }
  return "";
}

function readNumber(record: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const value = record[key];
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string" && value.trim() !== "") {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) return parsed;
    }
  }
  return null;
}

function normalizeTopMatch(raw: Record<string, unknown>, index: number): TopMatchRow | null {
  const property = asRecord(raw.property) ?? {};
  const requirement = asRecord(raw.requirement) ?? {};
  const propertyId = readNumber(property, ["id"]) ?? readNumber(raw, ["property_id"]);
  const requirementId = readNumber(requirement, ["id"]) ?? readNumber(raw, ["requirement_id"]);
  const propertyTitle =
    readString(property, ["title", "code"]) || readString(raw, ["property_title", "property_code", "property_label"]);
  const requirementContact =
    readString(requirement, ["contact_name", "contact_phone"]) ||
    readString(raw, ["contact_name", "buyer_name", "requirement_label"]);
  const intent = readString(requirement, ["intent"]) || readString(raw, ["intent"]);

  if (!propertyTitle && propertyId === null && !requirementContact && requirementId === null) return null;

  const locality = readString(property, ["locality"]) || readString(raw, ["property_locality", "locality"]);
  const price = readNumber(property, ["price_inr"]) ?? readNumber(raw, ["property_price_inr", "price_inr"]);
  const propertyMeta = [locality, price !== null ? formatPriceShort(price) : ""].filter(Boolean).join(" · ");
  const propertyLabel = propertyTitle || (propertyId !== null ? `Property #${propertyId}` : "Property");
  const requirementLabel = requirementContact
    ? requirementContact
    : intent
      ? `${titleCase(intent)} requirement`
      : requirementId !== null
        ? `Requirement #${requirementId}`
        : "Buyer requirement";
  const score = readNumber(raw, ["score", "match_score"]);

  return {
    key: `${propertyId ?? "p"}-${requirementId ?? "r"}-${index}`,
    score,
    propertyLabel,
    propertyMeta,
    requirementLabel,
  };
}

export function TopMatchesCard({ matches }: { matches: Record<string, unknown>[] }) {
  const rows = matches
    .map((match, index) => normalizeTopMatch(match, index))
    .filter((row): row is TopMatchRow => row !== null)
    .slice(0, 5);

  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <Handshake size={15} style={{ color: "var(--muted)" }} />
            Top matches
          </span>
        }
        actions={
          <Link to="/matches" className="small">
            View all
          </Link>
        }
      />
      {rows.length === 0 ? (
        <EmptyState
          icon={Handshake}
          title="No matches yet"
          description="Matches appear after buyer requirements are ingested from WhatsApp or the Imports screen and scored against your listings."
          action={
            <Link to="/imports" className="btn btn-outline btn-sm">
              Import requirements
            </Link>
          }
        />
      ) : (
        <div style={{ padding: "4px 10px" }}>
          {rows.map((row) => (
            <Link
              key={row.key}
              to="/matches"
              className="list-row"
              style={{ textDecoration: "none", color: "inherit", alignItems: "flex-start" }}
            >
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="small" style={{ display: "flex", gap: 6, alignItems: "baseline", minWidth: 0 }}>
                  <span className="strong truncate">{row.propertyLabel}</span>
                  <span className="xs muted" style={{ flex: "none" }}>
                    ↔
                  </span>
                  <span className="truncate">{row.requirementLabel}</span>
                </div>
                {row.propertyMeta ? <div className="xs muted truncate">{row.propertyMeta}</div> : null}
              </div>
              {row.score !== null ? (
                <Badge tone={scoreTone(row.score)} className="num">
                  {Math.round(row.score)}
                </Badge>
              ) : null}
            </Link>
          ))}
        </div>
      )}
    </Card>
  );
}

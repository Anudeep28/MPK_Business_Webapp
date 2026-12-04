/** Data quality — score snapshot, review queue, duplicates, integrity issues and runs. */
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Copy,
  GitMerge,
  History,
  RefreshCw,
  ScanLine,
  ShieldCheck,
} from "lucide-react";
import { api } from "../lib/api";
import type { DataQualityRun, DuplicateCandidate, PropertyMini, QualityScanResult, ReviewItem } from "../lib/types";
import {
  formatCompactNumber,
  formatDateTime,
  formatPct,
  formatPriceShort,
  relativeTime,
  statusLabel,
} from "../lib/format";
import { useAsync } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorState,
  Field,
  LoadingBlock,
  Modal,
  PageHeader,
  ProgressBar,
  ScoreRing,
  Select,
  Tabs,
  Textarea,
  useToast,
} from "../components/ui";
import { Pagination, PropertyPeekDrawer, ReasonTags } from "../components/ui-intel/shared";
import { QualityTrendChart } from "../components/ui-intel/charts";
import {
  entityHref,
  errorMessage,
  normaliseTrendPoints,
  propertyTitle,
  reviewCandidateIds,
  reviewCandidates,
  reviewPayloadRows,
  scorePercent,
  scoreToneClass,
} from "../components/ui-intel/utils";
import "../components/ui-intel/intel.css";

type QualityTab = "reviews" | "duplicates" | "integrity" | "runs";

const REVIEW_KIND_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All kinds" },
  { value: "duplicate_property", label: "Duplicate property" },
  { value: "duplicate_contact", label: "Duplicate contact" },
  { value: "integrity", label: "Integrity" },
  { value: "extraction", label: "Extraction" },
  { value: "matching", label: "Matching" },
  { value: "call", label: "Call" },
  { value: "import", label: "Import" },
];

const REVIEW_STATUS_OPTIONS: { value: string; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "resolved", label: "Resolved" },
  { value: "dismissed", label: "Dismissed" },
  { value: "", label: "All statuses" },
];

const SEVERITY_OPTIONS: { value: string; label: string }[] = [
  { value: "", label: "All severities" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

const KIND_LABELS: Record<string, string> = {
  duplicate_property: "Duplicate property",
  duplicate_contact: "Duplicate contact",
  integrity: "Integrity",
  extraction: "Extraction",
  matching: "Matching",
  call: "Call",
  import: "Import",
};

function kindLabel(kind: string): string {
  return KIND_LABELS[kind] || kind.replace(/_/g, " ");
}

function severityTone(severity: string | null | undefined): string {
  switch (severity) {
    case "high":
      return "red";
    case "medium":
      return "amber";
    case "low":
      return "muted";
    default:
      return "";
  }
}

function qualityTone(score: number): string {
  if (score >= 80) return "var(--success)";
  if (score >= 60) return "var(--warn)";
  return "var(--danger)";
}

function candidateMeta(property: PropertyMini): string {
  return [
    property.locality,
    property.price_inr ? formatPriceShort(property.price_inr) : null,
    property.area_sqft ? `${formatCompactNumber(property.area_sqft)} sq ft` : null,
    property.bhk ? `${property.bhk} BHK` : null,
    property.property_type ? property.property_type.replace(/_/g, " ") : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function candidatesFor(item: ReviewItem): PropertyMini[] {
  const candidates = reviewCandidates(item);
  const ids = reviewCandidateIds(item);
  const merged = [...candidates];
  for (const id of ids) {
    if (!merged.some((candidate) => candidate.id === id)) {
      merged.push({
        id,
        code: null,
        title: `Property #${id}`,
        transaction_type: null,
        property_type: null,
        locality: null,
        price_inr: null,
        area_sqft: null,
        bhk: null,
        status: null,
      });
    }
  }
  return merged;
}

function runDuration(run: DataQualityRun): string {
  if (!run.started_at || !run.finished_at) return "—";
  const ms = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return "—";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

type MergeState = {
  candidates: PropertyMini[];
  masterId: number;
  reviewItemId: number | null;
  label: string;
};

type ResolveState = { item: ReviewItem; action: "resolve" | "dismiss" };

export default function QualityPage() {
  const toast = useToast();
  const [tab, setTab] = useState<QualityTab>("reviews");
  const [scanning, setScanning] = useState(false);
  const [lastScan, setLastScan] = useState<QualityScanResult | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  const overview = useAsync(() => api.quality.overview(), []);

  /* review queue */
  const [reviewStatus, setReviewStatus] = useState("open");
  const [reviewKind, setReviewKind] = useState("");
  const [reviewSeverity, setReviewSeverity] = useState("");
  const [reviewPage, setReviewPage] = useState(1);
  const reviews = useAsync(
    () =>
      api.quality.reviews({
        status: reviewStatus || "all",
        kind: reviewKind || undefined,
        severity: reviewSeverity || undefined,
        page: reviewPage,
        page_size: 25,
      }),
    [reviewStatus, reviewKind, reviewSeverity, reviewPage],
  );
  const [expandedReview, setExpandedReview] = useState<number | null>(null);
  const [reviewMasters, setReviewMasters] = useState<Record<number, number>>({});

  /* duplicates */
  const duplicates = useAsync(() => api.quality.duplicates(), []);
  const [groupMasters, setGroupMasters] = useState<Record<string, number>>({});

  /* integrity */
  const [integrityPage, setIntegrityPage] = useState(1);
  const integrity = useAsync(
    () => api.quality.reviews({ kind: "integrity", status: "open", page: integrityPage, page_size: 25 }),
    [integrityPage],
  );

  /* runs */
  const [runPage, setRunPage] = useState(1);
  const runs = useAsync(() => api.quality.runs({ page: runPage, page_size: 15 }), [runPage]);

  /* modal state */
  const [mergeState, setMergeState] = useState<MergeState | null>(null);
  const [mergeNote, setMergeNote] = useState("");
  const [merging, setMerging] = useState(false);
  const [resolveState, setResolveState] = useState<ResolveState | null>(null);
  const [resolveNote, setResolveNote] = useState("");
  const [resolving, setResolving] = useState(false);
  const [peekPropertyId, setPeekPropertyId] = useState<number | null>(null);

  const snapshot = overview.data?.snapshot;

  const refreshAll = () => {
    overview.reload();
    reviews.reload();
    duplicates.reload();
    integrity.reload();
    runs.reload();
  };

  const runScan = async () => {
    if (scanning) return;
    setScanning(true);
    setScanError(null);
    try {
      const result = await api.quality.scan(false);
      setLastScan(result);
      toast.success(result.message || "Quality scan finished.");
      refreshAll();
    } catch (error) {
      const message = errorMessage(error);
      setScanError(message);
      toast.error(message);
    } finally {
      setScanning(false);
    }
  };

  const openResolve = (item: ReviewItem, action: "resolve" | "dismiss") => {
    setResolveNote("");
    setResolveState({ item, action });
  };

  const confirmResolve = async () => {
    if (!resolveState || resolving) return;
    setResolving(true);
    try {
      await api.quality.resolve(
        resolveState.item.id,
        resolveState.action,
        resolveNote.trim() || undefined,
      );
      toast.success(resolveState.action === "resolve" ? "Review item resolved." : "Review item dismissed.");
      setResolveState(null);
      refreshAll();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setResolving(false);
    }
  };

  const openMerge = (candidates: PropertyMini[], masterId: number, reviewItemId: number | null, label: string) => {
    setMergeNote("");
    setMergeState({ candidates, masterId, reviewItemId, label });
  };

  const confirmMerge = async () => {
    if (!mergeState || merging) return;
    const mergeIds = mergeState.candidates.filter((candidate) => candidate.id !== mergeState.masterId).map((candidate) => candidate.id);
    if (mergeIds.length === 0) {
      toast.error("Pick a master record and at least one record to merge into it.");
      return;
    }
    setMerging(true);
    try {
      if (mergeState.reviewItemId !== null) {
        // The resolve endpoint performs the merge itself when a merge resolution is
        // supplied, records the resolution and closes the item in one transaction.
        await api.quality.resolve(mergeState.reviewItemId, "resolve", mergeNote.trim() || undefined, {
          merge_master_id: mergeState.masterId,
          merge_ids: mergeIds,
        });
        toast.success("Duplicate properties merged and the review item resolved.");
      } else {
        const result = await api.properties.merge(mergeState.masterId, mergeIds, mergeNote.trim() || undefined);
        toast.success(result.message || "Duplicate properties merged.");
      }
      setMergeState(null);
      refreshAll();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setMerging(false);
    }
  };

  const subScores = useMemo(
    () =>
      snapshot
        ? [
            {
              label: "Completeness",
              value: snapshot.completeness,
              hint: "Required fields filled across listings, requirements and contacts.",
            },
            {
              label: "Validity",
              value: snapshot.validity,
              hint: "Values pass integrity rules: price sanity, locality and pincode conflicts.",
            },
            {
              label: "Uniqueness",
              value: snapshot.uniqueness,
              hint: "How little duplication remains in the catalogue.",
            },
            {
              label: "Freshness",
              value: snapshot.freshness,
              hint: "How recently records were seen or refreshed from your chats and calls.",
            },
          ]
        : [],
    [snapshot],
  );

  const reviewItems = reviews.data?.items ?? [];
  const duplicateGroups = duplicates.data ?? [];
  const integrityItems = integrity.data?.items ?? [];
  const recentIssues = overview.data?.recent_issues ?? [];
  const trends = useMemo(() => normaliseTrendPoints(overview.data?.trends), [overview.data]);
  const issuesByRule = overview.data?.issues_by_rule ?? [];

  const tabItems = [
    { value: "reviews" as QualityTab, label: "Review queue", count: reviews.data?.total },
    { value: "duplicates" as QualityTab, label: "Duplicates", count: duplicateGroups.length || undefined },
    { value: "integrity" as QualityTab, label: "Integrity issues", count: snapshot?.integrity_open },
    { value: "runs" as QualityTab, label: "Runs" },
  ];

  return (
    <div className="page">
      <PageHeader
        title="Data quality"
        subtitle="Normalise, deduplicate and validate every listing, requirement and contact — uncertain records wait in the review queue."
        actions={
          <>
            <Button variant="outline" icon={<RefreshCw size={14} />} onClick={refreshAll} loading={overview.loading}>
              Refresh
            </Button>
            <Button variant="primary" icon={<ScanLine size={15} />} loading={scanning} onClick={() => void runScan()}>
              Run scan
            </Button>
          </>
        }
      />

      {overview.error ? (
        <Card>
          <ErrorState message={overview.error} onRetry={overview.reload} />
        </Card>
      ) : overview.loading && !snapshot ? (
        <Card>
          <LoadingBlock label="Calculating quality snapshot…" rows={4} />
        </Card>
      ) : snapshot ? (
        <>
          <Card className="card-pad" style={{ marginBottom: 14 }}>
            <div className="intel-quality-hero">
              <ScoreRing score={snapshot.score} size={112} label="Overall data quality" />
              <div style={{ minWidth: 0 }}>
                <div className="row wrap gap-2" style={{ alignItems: "baseline" }}>
                  <h2 style={{ fontSize: 18 }}>Overall data quality</h2>
                  <Badge tone={snapshot.score >= 80 ? "green" : snapshot.score >= 60 ? "amber" : "red"}>
                    {formatPct(snapshot.score)}
                  </Badge>
                </div>
                <div className="small muted" style={{ margin: "3px 0 10px" }}>
                  A score of 100 means complete, valid, unique and fresh records. Uncertain data goes to the review queue
                  instead of being silently written.
                </div>
                {subScores.map((subScore) => (
                  <div key={subScore.label} className="intel-subscore">
                    <span className="intel-subscore-label">{subScore.label}</span>
                    <ProgressBar value={subScore.value} tone={qualityTone(subScore.value)} />
                    <span className="intel-subscore-value">{formatPct(subScore.value)}</span>
                    <span className="intel-subscore-hint">{subScore.hint}</span>
                  </div>
                ))}
              </div>
              <div className="intel-quality-actions">
                <Button variant="primary" icon={<ScanLine size={14} />} loading={scanning} onClick={() => void runScan()}>
                  Run scan
                </Button>
                <Link to="/settings" className="btn btn-outline" style={{ textDecoration: "none" }}>
                  Quality thresholds
                </Link>
                <div className="xs muted right">
                  Last scan: {snapshot.last_run_at ? relativeTime(snapshot.last_run_at) : "never run"}
                </div>
              </div>
            </div>
          </Card>

          {scanError ? (
            <div className="intel-note danger" role="alert" style={{ marginBottom: 14 }}>
              <AlertTriangle size={14} />
              <div>Scan failed: {scanError}</div>
            </div>
          ) : null}

          {lastScan ? (
            <Card className="card-pad" style={{ marginBottom: 14 }}>
              <div className="row-between wrap">
                <div className="row gap-2">
                  <Badge tone="green" dot>
                    Scan complete
                  </Badge>
                  <span className="small">{lastScan.message}</span>
                </div>
                <span className="xs muted">
                  run #{lastScan.run_id} · {lastScan.duration_ms.toLocaleString("en-IN")} ms
                </span>
              </div>
              <div className="intel-match-facts mt-2">
                <span className="intel-match-fact">{lastScan.duplicate_groups} duplicate groups</span>
                <span className="intel-match-fact">{lastScan.duplicates_found} duplicates found</span>
                <span className="intel-match-fact">{lastScan.integrity_issues} integrity issues</span>
                <span className="intel-match-fact">{lastScan.review_items_created} review items created</span>
                <span className="intel-match-fact">score {Math.round(lastScan.score)}</span>
              </div>
            </Card>
          ) : null}

          <div className="intel-stat-grid">
            <div className="intel-stat">
              <div className="intel-stat-label">Properties</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.total_properties)}</div>
            </div>
            <div className="intel-stat">
              <div className="intel-stat-label">Contacts</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.total_contacts)}</div>
            </div>
            <div className="intel-stat">
              <div className="intel-stat-label">Requirements</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.total_requirements)}</div>
            </div>
            <div className={`intel-stat ${snapshot.missing_price > 0 ? "tone-warning" : ""}`}>
              <div className="intel-stat-label">Missing price</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.missing_price)}</div>
            </div>
            <div className={`intel-stat ${snapshot.missing_area > 0 ? "tone-warning" : ""}`}>
              <div className="intel-stat-label">Missing area</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.missing_area)}</div>
            </div>
            <div className={`intel-stat ${snapshot.missing_locality > 0 ? "tone-warning" : ""}`}>
              <div className="intel-stat-label">Missing locality</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.missing_locality)}</div>
            </div>
            <div className={`intel-stat ${snapshot.unverified > 0 ? "tone-warning" : ""}`}>
              <div className="intel-stat-label">Unverified listings</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.unverified)}</div>
            </div>
            <button
              type="button"
              className={`intel-stat ${snapshot.duplicates_open > 0 ? "tone-danger" : "tone-positive"}`}
              onClick={() => setTab("duplicates")}
              aria-label="Open duplicate review"
            >
              <div className="intel-stat-label">Open duplicates</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.duplicates_open)}</div>
            </button>
            <button
              type="button"
              className={`intel-stat ${snapshot.integrity_open > 0 ? "tone-danger" : "tone-positive"}`}
              onClick={() => setTab("integrity")}
              aria-label="Open integrity issues"
            >
              <div className="intel-stat-label">Open integrity issues</div>
              <div className="intel-stat-value">{formatCompactNumber(snapshot.integrity_open)}</div>
            </button>
          </div>

          {trends.length > 0 || issuesByRule.length > 0 ? (
            <div className="grid g-2 mt-4" style={{ marginTop: 14, alignItems: "stretch" }}>
              {trends.length > 0 ? (
                <Card>
                  <CardHeader title="14-day trend" sub="Listings added vs issues found" />
                  <div className="card-body" style={{ paddingTop: 8 }}>
                    <QualityTrendChart points={trends} />
                  </div>
                </Card>
              ) : null}
              {issuesByRule.length > 0 ? (
                <Card>
                  <CardHeader title="Issues by rule" sub="Open findings grouped by validation rule" />
                  <div className="card-body">
                    <div className="list-tight">
                      {issuesByRule.slice(0, 8).map((issue) => (
                        <div key={`${issue.rule}-${issue.severity}`} className="list-row">
                          <span className="small truncate" style={{ flex: 1 }}>
                            {issue.rule.replace(/_/g, " ")}
                          </span>
                          <Badge tone={severityTone(issue.severity)}>{statusLabel(issue.severity)}</Badge>
                          <span className="strong num">{issue.count}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </Card>
              ) : null}
            </div>
          ) : null}

          <div className="intel-tab-bar">
            <Tabs items={tabItems} value={tab} onChange={setTab} />
            <span className="intel-tab-hint">
              {tab === "reviews"
                ? "Everything uncertain lands here first — resolve or dismiss each item."
                : tab === "duplicates"
                  ? "Merge groups keep one master record and re-point references."
                  : tab === "integrity"
                    ? "Validation findings from the latest scan and the integrity review queue."
                    : "History of data-quality scans with score, findings and duration."}
            </span>
          </div>

          {/* ------------------------------------------------------- reviews */}
          {tab === "reviews" ? (
            <Card>
              <div className="card-body" style={{ paddingBottom: 6 }}>
                <div className="intel-review-toolbar">
                  <div className="intel-filter">
                    <span className="label" id="review-status-label">
                      Status
                    </span>
                    <Select
                      aria-labelledby="review-status-label"
                      value={reviewStatus}
                      onChange={(event) => {
                        setReviewStatus(event.target.value);
                        setReviewPage(1);
                      }}
                    >
                      {REVIEW_STATUS_OPTIONS.map((option) => (
                        <option key={option.value || "all"} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="intel-filter">
                    <span className="label" id="review-kind-label">
                      Kind
                    </span>
                    <Select
                      aria-labelledby="review-kind-label"
                      value={reviewKind}
                      onChange={(event) => {
                        setReviewKind(event.target.value);
                        setReviewPage(1);
                      }}
                    >
                      {REVIEW_KIND_OPTIONS.map((option) => (
                        <option key={option.value || "all"} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="intel-filter">
                    <span className="label" id="review-severity-label">
                      Severity
                    </span>
                    <Select
                      aria-labelledby="review-severity-label"
                      value={reviewSeverity}
                      onChange={(event) => {
                        setReviewSeverity(event.target.value);
                        setReviewPage(1);
                      }}
                    >
                      {SEVERITY_OPTIONS.map((option) => (
                        <option key={option.value || "all"} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<RefreshCw size={13} />}
                    className="ml-auto"
                    loading={reviews.loading}
                    onClick={reviews.reload}
                  >
                    Refresh queue
                  </Button>
                </div>
              </div>
              {reviews.error ? (
                <ErrorState message={reviews.error} onRetry={reviews.reload} />
              ) : reviews.loading && reviewItems.length === 0 ? (
                <LoadingBlock label="Loading review queue…" />
              ) : reviewItems.length === 0 ? (
                <EmptyState
                  icon={ShieldCheck}
                  title="Review queue is clear"
                  description="No review items match this filter. Run a scan to check for duplicates and validation issues."
                  action={
                    <Button variant="outline" size="sm" icon={<ScanLine size={13} />} loading={scanning} onClick={() => void runScan()}>
                      Run scan
                    </Button>
                  }
                />
              ) : (
                <>
                  <div className="table-wrap" style={{ border: 0, borderRadius: 0 }}>
                    <table className="data">
                      <thead>
                        <tr>
                          <th>Kind</th>
                          <th>Severity</th>
                          <th>Finding</th>
                          <th>Entity</th>
                          <th>Created</th>
                          <th className="right">Actions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {reviewItems.map((item) => {
                          const href = entityHref(item.entity_type, item.entity_id);
                          const candidates = candidatesFor(item);
                          const expanded = expandedReview === item.id;
                          const storedMaster = reviewMasters[item.id];
                          const masterId =
                            storedMaster !== undefined && candidates.some((candidate) => candidate.id === storedMaster)
                              ? storedMaster
                              : candidates[0]?.id ?? 0;
                          return (
                            <Fragment key={item.id}>
                              <tr>
                                <td>
                                  <Badge tone={item.kind === "duplicate_property" ? "amber" : "muted"}>
                                    {kindLabel(item.kind)}
                                  </Badge>
                                </td>
                                <td>
                                  <Badge tone={severityTone(item.severity)}>{statusLabel(item.severity)}</Badge>
                                </td>
                                <td style={{ maxWidth: 360 }}>
                                  <div className="intel-review-title">{item.title}</div>
                                  {item.detail ? <div className="intel-review-detail">{item.detail}</div> : null}
                                </td>
                                <td>
                                  {item.entity_type ? (
                                    href ? (
                                      <Link to={href} className="small">
                                        {item.entity_label || `${item.entity_type} #${item.entity_id}`}
                                      </Link>
                                    ) : (
                                      <span className="small muted">
                                        {item.entity_label || `${item.entity_type} #${item.entity_id}`}
                                      </span>
                                    )
                                  ) : (
                                    <span className="muted">—</span>
                                  )}
                                </td>
                                <td className="num">
                                  <div className="small">{relativeTime(item.created_at)}</div>
                                  <div className="cell-sub">{formatDateTime(item.created_at)}</div>
                                </td>
                                <td>
                                  <div className="intel-row-actions">
                                    {item.kind === "duplicate_property" ? (
                                      <>
                                        <Button
                                          size="sm"
                                          variant="outline"
                                          onClick={() => setExpandedReview(expanded ? null : item.id)}
                                        >
                                          {expanded ? "Hide" : "Compare"}
                                        </Button>
                                        <Button
                                          size="sm"
                                          variant="outline"
                                          disabled={candidates.length < 2}
                                          onClick={() => {
                                            setReviewMasters((current) => ({ ...current, [item.id]: masterId }));
                                            openMerge(candidates, masterId, item.id, item.title);
                                          }}
                                        >
                                          Merge
                                        </Button>
                                      </>
                                    ) : null}
                                    <Button size="sm" variant="secondary" onClick={() => openResolve(item, "resolve")}>
                                      Resolve
                                    </Button>
                                    <Button size="sm" variant="ghost" onClick={() => openResolve(item, "dismiss")}>
                                      Dismiss
                                    </Button>
                                  </div>
                                </td>
                              </tr>
                              {expanded ? (
                                <tr key={`${item.id}-compare`} className="intel-compare-row">
                                  <td colSpan={6}>
                                    <div className="row-between" style={{ marginBottom: 8 }}>
                                      <span className="small strong">Compare duplicate candidates</span>
                                      <span className="xs muted">
                                        Pick the master to keep; the others are merged into it.
                                      </span>
                                    </div>
                                    {candidates.length > 0 ? (
                                      <div className="intel-compare">
                                        {candidates.slice(0, 4).map((candidate) => (
                                          <div
                                            key={candidate.id}
                                            className={`intel-compare-card ${masterId === candidate.id ? "master" : ""}`}
                                          >
                                            <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                                              <input
                                                type="radio"
                                                name={`review-master-${item.id}`}
                                                checked={masterId === candidate.id}
                                                aria-label={`Keep ${propertyTitle(candidate)} as master`}
                                                onChange={() =>
                                                  setReviewMasters((current) => ({ ...current, [item.id]: candidate.id }))
                                                }
                                              />
                                              <div style={{ minWidth: 0 }}>
                                                <div className="intel-compare-title">{propertyTitle(candidate)}</div>
                                                <div className="xs muted">{candidateMeta(candidate) || "No details in review payload"}</div>
                                                <button
                                                  type="button"
                                                  className="intel-link-btn mt-2"
                                                  onClick={() => setPeekPropertyId(candidate.id)}
                                                >
                                                  View listing
                                                </button>
                                              </div>
                                            </div>
                                          </div>
                                        ))}
                                      </div>
                                    ) : (
                                      <div className="intel-compare">
                                        {reviewPayloadRows(item)
                                          .slice(0, 6)
                                          .map((row) => (
                                            <div key={row.key} className="intel-compare-card">
                                              <div className="intel-compare-title">{row.key.replace(/_/g, " ")}</div>
                                              <div className="xs muted" style={{ wordBreak: "break-word" }}>
                                                {row.value}
                                              </div>
                                            </div>
                                          ))}
                                      </div>
                                    )}
                                    <div className="intel-dup-actions mt-4">
                                      <Button
                                        size="sm"
                                        variant="primary"
                                        icon={<GitMerge size={13} />}
                                        disabled={candidates.length < 2}
                                        onClick={() => openMerge(candidates, masterId, item.id, item.title)}
                                      >
                                        Merge {Math.max(candidates.length, 0)} candidates
                                      </Button>
                                      {candidates.length < 2 ? (
                                        <span className="xs muted">
                                          Candidate listings are not included in this review payload.
                                        </span>
                                      ) : null}
                                    </div>
                                  </td>
                                </tr>
                              ) : null}
                            </Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <div className="card-body">
                    <Pagination
                      page={reviewPage}
                      pages={reviews.data?.pages ?? 0}
                      total={reviews.data?.total ?? 0}
                      loading={reviews.loading}
                      onChange={setReviewPage}
                      unit="review items"
                    />
                  </div>
                </>
              )}
            </Card>
          ) : null}

          {/* ---------------------------------------------------- duplicates */}
          {tab === "duplicates" ? (
            duplicates.error ? (
              <Card>
                <ErrorState message={duplicates.error} onRetry={duplicates.reload} />
              </Card>
            ) : duplicates.loading && duplicateGroups.length === 0 ? (
              <Card>
                <LoadingBlock label="Loading duplicate groups…" />
              </Card>
            ) : duplicateGroups.length === 0 ? (
              <Card>
                <EmptyState
                  icon={Copy}
                  title="No duplicate groups found"
                  description="Your catalogue looks unique. Run a scan after importing or adding more listings to check again."
                  action={
                    <Button variant="outline" size="sm" icon={<ScanLine size={13} />} loading={scanning} onClick={() => void runScan()}>
                      Run scan
                    </Button>
                  }
                />
              </Card>
            ) : (
              <div className="intel-dup-list">
                {duplicateGroups.map((group) => {
                  const candidates: DuplicateCandidate[] = group.properties;
                  const properties = candidates.map((candidate) => candidate.property);
                  const storedMaster = groupMasters[group.group_key];
                  const masterId =
                    storedMaster !== undefined && properties.some((property) => property.id === storedMaster)
                      ? storedMaster
                      : properties[0]?.id ?? 0;
                  const groupPercent = scorePercent(group.score) ?? 0;
                  return (
                    <Card key={group.group_key} className="intel-dup-group">
                      <div className="intel-dup-head">
                        <span className="intel-dup-title">Duplicate group</span>
                        <Badge tone={scoreToneClass(groupPercent)}>{Math.round(groupPercent)}% similarity</Badge>
                        <Badge tone="muted">{properties.length} candidates</Badge>
                        {group.review_item_id ? <Badge tone="blue">review #{group.review_item_id}</Badge> : null}
                        <div className="intel-dup-actions ml-auto">
                          <Button
                            size="sm"
                            variant="primary"
                            icon={<GitMerge size={13} />}
                            disabled={properties.length < 2}
                            onClick={() => openMerge(properties, masterId, group.review_item_id, "Duplicate group")}
                          >
                            Merge {properties.length} properties
                          </Button>
                        </div>
                      </div>
                      <div className="intel-dup-body">
                        <div className="small muted">
                          Select the record to keep as the master. Other candidates are merged into it and their
                          references move across.
                        </div>
                        <div className="intel-candidates">
                          {candidates.map((candidate) => {
                            const property = candidate.property;
                            const isMaster = masterId === property.id;
                            return (
                              <label key={property.id} className={`intel-candidate ${isMaster ? "master" : ""}`}>
                                <input
                                  type="radio"
                                  name={`dup-group-${group.group_key}`}
                                  checked={isMaster}
                                  aria-label={`Keep ${propertyTitle(property)} as master`}
                                  onChange={() => setGroupMasters((current) => ({ ...current, [group.group_key]: property.id }))}
                                />
                                <div style={{ minWidth: 0 }}>
                                  <div className="intel-candidate-title">{propertyTitle(property)}</div>
                                  <div className="intel-candidate-meta">
                                    {candidateMeta(property) || "No details"}
                                  </div>
                                  <div className="mt-2">
                                    <ReasonTags
                                      reasons={candidate.reasons.map((reason) => ({ label: reason, detail: null, impact: null }))}
                                      max={4}
                                    />
                                  </div>
                                  <button
                                    type="button"
                                    className="intel-link-btn mt-2"
                                    onClick={(event) => {
                                      event.preventDefault();
                                      event.stopPropagation();
                                      setPeekPropertyId(property.id);
                                    }}
                                  >
                                    View listing
                                  </button>
                                </div>
                                <div className="right">
                                  <Badge tone={scoreToneClass(scorePercent(candidate.score) ?? 0)}>
                                    {Math.round(scorePercent(candidate.score) ?? 0)}%
                                  </Badge>
                                  {isMaster ? (
                                    <div className="xs" style={{ color: "var(--brand)", fontWeight: 650, marginTop: 4 }}>
                                      Master
                                    </div>
                                  ) : null}
                                </div>
                              </label>
                            );
                          })}
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )
          ) : null}

          {/* ----------------------------------------------------- integrity */}
          {tab === "integrity" ? (
            <div style={{ display: "grid", gap: 14 }}>
              <Card>
                <CardHeader
                  title="Latest scan findings"
                  sub={`${recentIssues.length} issue${recentIssues.length === 1 ? "" : "s"} from the latest quality snapshot`}
                />
                {recentIssues.length === 0 ? (
                  <EmptyState
                    icon={ShieldCheck}
                    title="No integrity issues in the latest snapshot"
                    description="Run a scan to validate listings, requirements and contacts against the data rules."
                    action={
                      <Button variant="outline" size="sm" icon={<ScanLine size={13} />} loading={scanning} onClick={() => void runScan()}>
                        Run scan
                      </Button>
                    }
                  />
                ) : (
                  <div className="table-wrap" style={{ border: 0, borderRadius: 0 }}>
                    <table className="data">
                      <thead>
                        <tr>
                          <th>Rule</th>
                          <th>Severity</th>
                          <th>Entity</th>
                          <th>Message</th>
                          <th>Suggested fix</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recentIssues.map((issue, index) => {
                          const href = entityHref(issue.entity_type, issue.entity_id);
                          return (
                            <tr key={`${issue.rule}-${issue.entity_type}-${issue.entity_id}-${index}`}>
                              <td className="small" style={{ fontWeight: 600 }}>
                                {issue.rule.replace(/_/g, " ")}
                              </td>
                              <td>
                                <Badge tone={severityTone(issue.severity)}>{statusLabel(issue.severity)}</Badge>
                              </td>
                              <td>
                                {href ? (
                                  <Link to={href} className="small">
                                    {issue.label}
                                  </Link>
                                ) : (
                                  <span className="small muted">{issue.label}</span>
                                )}
                              </td>
                              <td className="small" style={{ maxWidth: 360 }}>
                                {issue.message}
                              </td>
                              <td className="small muted" style={{ maxWidth: 220 }}>
                                {issue.suggested_value === null || issue.suggested_value === undefined
                                  ? "—"
                                  : typeof issue.suggested_value === "object"
                                    ? JSON.stringify(issue.suggested_value)
                                    : String(issue.suggested_value)}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>

              <Card>
                <CardHeader
                  title="Open integrity review items"
                  sub="Resolve after correcting the record, or dismiss if the finding is a false positive."
                  actions={
                    <Button size="sm" variant="outline" icon={<RefreshCw size={13} />} onClick={integrity.reload} loading={integrity.loading}>
                      Refresh
                    </Button>
                  }
                />
                {integrity.error ? (
                  <ErrorState message={integrity.error} onRetry={integrity.reload} />
                ) : integrity.loading && integrityItems.length === 0 ? (
                  <LoadingBlock label="Loading integrity review items…" />
                ) : integrityItems.length === 0 ? (
                  <EmptyState icon={ShieldCheck} title="No open integrity review items" description="Everything validation flagged has been reviewed." />
                ) : (
                  <>
                    <div className="table-wrap" style={{ border: 0, borderRadius: 0 }}>
                      <table className="data">
                        <thead>
                          <tr>
                            <th>Severity</th>
                            <th>Finding</th>
                            <th>Entity</th>
                            <th>Created</th>
                            <th className="right">Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {integrityItems.map((item) => {
                            const href = entityHref(item.entity_type, item.entity_id);
                            return (
                              <tr key={item.id}>
                                <td>
                                  <Badge tone={severityTone(item.severity)}>{statusLabel(item.severity)}</Badge>
                                </td>
                                <td style={{ maxWidth: 420 }}>
                                  <div className="intel-review-title">{item.title}</div>
                                  {item.detail ? <div className="intel-review-detail">{item.detail}</div> : null}
                                </td>
                                <td>
                                  {href ? (
                                    <Link to={href} className="small">
                                      {item.entity_label || `${item.entity_type} #${item.entity_id}`}
                                    </Link>
                                  ) : (
                                    <span className="small muted">—</span>
                                  )}
                                </td>
                                <td className="num small">{relativeTime(item.created_at)}</td>
                                <td>
                                  <div className="intel-row-actions">
                                    <Button size="sm" variant="secondary" onClick={() => openResolve(item, "resolve")}>
                                      Resolve
                                    </Button>
                                    <Button size="sm" variant="ghost" onClick={() => openResolve(item, "dismiss")}>
                                      Dismiss
                                    </Button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    <div className="card-body">
                      <Pagination
                        page={integrityPage}
                        pages={integrity.data?.pages ?? 0}
                        total={integrity.data?.total ?? 0}
                        loading={integrity.loading}
                        onChange={setIntegrityPage}
                        unit="issues"
                      />
                    </div>
                  </>
                )}
              </Card>
            </div>
          ) : null}

          {/* ---------------------------------------------------------- runs */}
          {tab === "runs" ? (
            <Card>
              <CardHeader
                title="Scan runs"
                sub="Every quality scan is recorded with its score, findings and duration."
                actions={
                  <Button size="sm" variant="outline" icon={<RefreshCw size={13} />} onClick={runs.reload} loading={runs.loading}>
                    Refresh
                  </Button>
                }
              />
              {runs.error ? (
                <ErrorState message={runs.error} onRetry={runs.reload} />
              ) : runs.loading && (runs.data?.items.length ?? 0) === 0 ? (
                <LoadingBlock label="Loading scan runs…" />
              ) : (runs.data?.items.length ?? 0) === 0 ? (
                <EmptyState
                  icon={History}
                  title="No scans have run yet"
                  description="Run a scan to check duplicates, validation rules and freshness."
                  action={
                    <Button variant="primary" size="sm" icon={<ScanLine size={13} />} loading={scanning} onClick={() => void runScan()}>
                      Run scan
                    </Button>
                  }
                />
              ) : (
                <>
                  <div className="table-wrap" style={{ border: 0, borderRadius: 0 }}>
                    <table className="data">
                      <thead>
                        <tr>
                          <th>Run</th>
                          <th>Started</th>
                          <th>Score</th>
                          <th>Findings</th>
                          <th>Trigger</th>
                          <th>Duration</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(runs.data?.items ?? []).map((run) => (
                          <tr key={run.id}>
                            <td className="num strong">#{run.id}</td>
                            <td>
                              <div className="small">{relativeTime(run.started_at)}</div>
                              <div className="cell-sub">{formatDateTime(run.started_at)}</div>
                            </td>
                            <td>
                              {run.score !== null ? (
                                <Badge tone={run.score >= 80 ? "green" : run.score >= 60 ? "amber" : "red"}>
                                  {formatPct(run.score)}
                                </Badge>
                              ) : (
                                <span className="muted">—</span>
                              )}
                            </td>
                            <td className="num">{formatCompactNumber(run.findings_count)}</td>
                            <td>
                              <Badge tone="muted">{statusLabel(run.triggered_by)}</Badge>
                            </td>
                            <td className="num small">{runDuration(run)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="card-body">
                    <Pagination
                      page={runPage}
                      pages={runs.data?.pages ?? 0}
                      total={runs.data?.total ?? 0}
                      loading={runs.loading}
                      onChange={setRunPage}
                      unit="runs"
                    />
                  </div>
                </>
              )}
            </Card>
          ) : null}
        </>
      ) : null}

      {/* ----------------------------------------------------- merge modal */}
      <Modal
        open={mergeState !== null}
        onClose={() => (merging ? undefined : setMergeState(null))}
        title="Merge duplicate properties"
        sub="Choose the master record to keep. This cannot be undone."
        wide
        footer={
          <>
            <Button variant="ghost" onClick={() => setMergeState(null)} disabled={merging}>
              Cancel
            </Button>
            <Button
              variant="danger"
              icon={<GitMerge size={14} />}
              loading={merging}
              disabled={!mergeState || mergeState.candidates.length < 2}
              onClick={() => void confirmMerge()}
            >
              Merge properties
            </Button>
          </>
        }
      >
        {mergeState ? (
          <div>
            <div className="intel-note danger">
              <AlertTriangle size={15} style={{ flex: "none", marginTop: 1 }} />
              <div>
                Merging keeps the master record and marks the other {mergeState.candidates.length - 1} record
                {mergeState.candidates.length - 1 === 1 ? "" : "s"} as duplicates. Conversations, matches and
                references move to the master. This is audited and cannot be undone.
              </div>
            </div>
            <div className="intel-candidates mt-4">
              {mergeState.candidates.map((candidate) => {
                const isMaster = candidate.id === mergeState.masterId;
                return (
                  <label key={candidate.id} className={`intel-candidate ${isMaster ? "master" : ""}`}>
                    <input
                      type="radio"
                      name="merge-master"
                      checked={isMaster}
                      aria-label={`Keep ${propertyTitle(candidate)} as master`}
                      onChange={() => setMergeState((current) => (current ? { ...current, masterId: candidate.id } : current))}
                    />
                    <div style={{ minWidth: 0 }}>
                      <div className="intel-candidate-title">{propertyTitle(candidate)}</div>
                      <div className="intel-candidate-meta">{candidateMeta(candidate) || "No details available"}</div>
                    </div>
                    <div className="right">
                      <Badge tone={isMaster ? "brand" : "muted"}>{isMaster ? "Master — keep" : "Merge into master"}</Badge>
                    </div>
                  </label>
                );
              })}
            </div>
            <div className="mt-4">
              <Field label="Merge note (optional)" htmlFor="merge-note">
                <Textarea
                  id="merge-note"
                  value={mergeNote}
                  placeholder="e.g. Keeping the record from the owner's latest message."
                  onChange={(event) => setMergeNote(event.target.value)}
                />
              </Field>
            </div>
          </div>
        ) : null}
      </Modal>

      {/* --------------------------------------------------- resolve modal */}
      <Modal
        open={resolveState !== null}
        onClose={() => (resolving ? undefined : setResolveState(null))}
        title={resolveState?.action === "dismiss" ? "Dismiss review item" : "Resolve review item"}
        sub={resolveState ? resolveState.item.title : undefined}
        footer={
          <>
            <Button variant="ghost" onClick={() => setResolveState(null)} disabled={resolving}>
              Cancel
            </Button>
            <Button
              variant={resolveState?.action === "dismiss" ? "outline" : "primary"}
              loading={resolving}
              onClick={() => void confirmResolve()}
            >
              {resolveState?.action === "dismiss" ? "Dismiss item" : "Mark resolved"}
            </Button>
          </>
        }
      >
        {resolveState ? (
          <div>
            <p className="small" style={{ color: "var(--ink-2)" }}>
              {resolveState.action === "dismiss"
                ? "Dismissing keeps the record as-is and removes the item from the open queue."
                : "Resolving records that you have reviewed this item. Add a note for the audit trail."}
            </p>
            {resolveState.item.detail ? <div className="intel-note mt-2">{resolveState.item.detail}</div> : null}
            <div className="mt-4">
              <Field label="Review note (optional)" htmlFor="resolve-note">
                <Textarea
                  id="resolve-note"
                  value={resolveNote}
                  placeholder="e.g. Corrected the locality and price after calling the owner."
                  onChange={(event) => setResolveNote(event.target.value)}
                />
              </Field>
            </div>
          </div>
        ) : null}
      </Modal>

      <PropertyPeekDrawer propertyId={peekPropertyId} onClose={() => setPeekPropertyId(null)} />
    </div>
  );
}

/** Buyer requirements — filter, inspect, match and manage buyer needs. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Handshake, MessageSquare, Pencil, Plus, RefreshCw, Target, UserRound } from "lucide-react";
import { api } from "../lib/api";
import type { Locality, Match, Requirement } from "../lib/types";
import { formatBhk, formatDate, formatPct, formatPriceShort, relativeTime, statusLabel } from "../lib/format";
import { useAsync, useDebouncedValue, useMediaQuery } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  Drawer,
  EmptyState,
  ErrorState,
  KV,
  LoadingBlock,
  PageHeader,
  SearchInput,
  Select,
  Tabs,
  useToast,
} from "../components/ui";
import { RequirementFormModal } from "../components/ui-intel/RequirementForm";
import {
  MatchActions,
  PropertyPeekDrawer,
  ReasonDetails,
  ReasonTags,
  StatusBadge,
} from "../components/ui-intel/shared";
import {
  REQUIREMENT_SORT_OPTIONS,
  REQUIREMENT_STATUSES,
  areaRangeLabel,
  bhkLabel,
  budgetLabel,
  errorMessage,
  intentLabel,
  intentTone,
  matchReasons,
  parseNumberInput,
  propertyFacts,
  propertyTitle,
  propertyTypeLabel,
  scoreToneClass,
  urgencyLabel,
  urgencyTone,
} from "../components/ui-intel/utils";
import "../components/ui-intel/intel.css";

const PAGE_SIZE = 20;

function confidenceText(value: number | null): string {
  if (value === null || value === undefined) return "—";
  const pct = value <= 1 ? value * 100 : value;
  return formatPct(pct);
}

export default function RequirementsPage() {
  const toast = useToast();
  const isCompact = useMediaQuery("(max-width: 900px)");
  const [searchParams, setSearchParams] = useSearchParams();

  /* deep link: /requirements?requirement=<id> (e.g. from Inbox extraction cards) */
  const deepLinkValue = searchParams.get("requirement");
  const deepLinkRequirementId = useMemo(() => {
    if (!deepLinkValue) return null;
    const parsed = Number.parseInt(deepLinkValue, 10);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }, [deepLinkValue]);

  const clearRequirementParam = useCallback(() => {
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("requirement");
        return next;
      },
      { replace: true },
    );
  }, [setSearchParams]);

  /* filters */
  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search, 320);
  const [intent, setIntent] = useState<"all" | "buy" | "rent">("all");
  const [status, setStatus] = useState("");
  const [locality, setLocality] = useState("");
  const debouncedLocality = useDebouncedValue(locality, 380);
  const [budgetMin, setBudgetMin] = useState("");
  const [budgetMax, setBudgetMax] = useState("");
  const debouncedBudgetMin = useDebouncedValue(budgetMin, 420);
  const debouncedBudgetMax = useDebouncedValue(budgetMax, 420);
  const [sort, setSort] = useState("-created_at");
  const [page, setPage] = useState(1);

  /* ui state */
  const [selected, setSelected] = useState<Requirement | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Requirement | null>(null);
  const [peekPropertyId, setPeekPropertyId] = useState<number | null>(null);
  const [statusBusyId, setStatusBusyId] = useState<number | null>(null);

  /* drawer data */
  const [matches, setMatches] = useState<Match[]>([]);
  const [matchesLoading, setMatchesLoading] = useState(false);
  const [matchesError, setMatchesError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const matchToken = useRef(0);

  const list = useAsync(
    () =>
      api.requirements.list({
        q: q.trim() || undefined,
        intent: intent === "all" ? undefined : intent,
        status: status || undefined,
        locality: debouncedLocality.trim() || undefined,
        min_budget: parseNumberInput(debouncedBudgetMin) ?? undefined,
        max_budget: parseNumberInput(debouncedBudgetMax) ?? undefined,
        sort,
        page,
        page_size: PAGE_SIZE,
      }),
    [q, intent, status, debouncedLocality, debouncedBudgetMin, debouncedBudgetMax, sort, page],
  );

  const localitiesState = useAsync<Locality[]>(
    () => api.settings.localities().catch(() => [] as Locality[]),
    [],
  );

  useEffect(() => {
    setPage(1);
  }, [q, intent, status, debouncedLocality, debouncedBudgetMin, debouncedBudgetMax, sort]);

  /* Open the deep-linked requirement drawer (?requirement=<id>) and drop dead links. */
  useEffect(() => {
    if (deepLinkValue === null) return;
    if (deepLinkRequirementId === null) {
      clearRequirementParam();
      return;
    }
    let cancelled = false;
    api.requirements
      .get(deepLinkRequirementId)
      .then((requirement) => {
        if (!cancelled) setSelected(requirement);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        toast.error(errorMessage(error));
        clearRequirementParam();
      });
    return () => {
      cancelled = true;
    };
  }, [deepLinkValue, deepLinkRequirementId, clearRequirementParam, toast]);

  const loadMatches = useCallback(async (requirementId: number) => {
    const token = matchToken.current + 1;
    matchToken.current = token;
    setMatchesLoading(true);
    setMatchesError(null);
    try {
      const rows = await api.requirements.matches(requirementId);
      if (matchToken.current === token) setMatches(rows);
    } catch (error) {
      if (matchToken.current === token) setMatchesError(errorMessage(error));
    } finally {
      if (matchToken.current === token) setMatchesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selected) {
      void loadMatches(selected.id);
    } else {
      matchToken.current += 1;
      setMatches([]);
      setMatchesError(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id, loadMatches]);

  const requirements = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const pages = list.data?.pages ?? 0;
  const hasFilters =
    q.trim() !== "" ||
    intent !== "all" ||
    status !== "" ||
    debouncedLocality.trim() !== "" ||
    debouncedBudgetMin.trim() !== "" ||
    debouncedBudgetMax.trim() !== "";

  const clearFilters = () => {
    setSearch("");
    setIntent("all");
    setStatus("");
    setLocality("");
    setBudgetMin("");
    setBudgetMax("");
    setSort("-created_at");
    setPage(1);
  };

  const closeDrawer = useCallback(() => {
    setSelected(null);
    if (deepLinkValue !== null) clearRequirementParam();
  }, [deepLinkValue, clearRequirementParam]);

  const changeStatus = async (requirement: Requirement, nextStatus: string) => {
    if (nextStatus === requirement.status) return;
    setStatusBusyId(requirement.id);
    try {
      const updated = await api.requirements.update(requirement.id, { status: nextStatus });
      toast.success(`Requirement marked ${statusLabel(nextStatus).toLowerCase()}.`);
      setSelected((current) => (current && current.id === updated.id ? updated : current));
      list.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setStatusBusyId(null);
    }
  };

  const refreshMatches = async () => {
    if (!selected || refreshing) return;
    setRefreshing(true);
    try {
      const rows = await api.requirements.refreshMatches(selected.id);
      setMatches(rows);
      const best = rows.reduce((max, row) => Math.max(max, row.score), 0);
      setSelected((current) =>
        current && current.id === selected.id
          ? { ...current, match_count: rows.length, best_match_score: rows.length ? best : null }
          : current,
      );
      toast.success(rows.length ? `Found ${rows.length} matches for this requirement.` : "No matching listings found yet.");
      list.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setRefreshing(false);
    }
  };

  const afterMatchChange = async () => {
    if (!selected) return;
    await loadMatches(selected.id);
    list.reload();
    try {
      const fresh = await api.requirements.get(selected.id);
      setSelected((current) => (current && current.id === fresh.id ? fresh : current));
    } catch {
      /* the list reload already refreshes the visible state */
    }
  };

  const openEdit = (requirement: Requirement) => {
    setEditing(requirement);
    setFormOpen(true);
  };

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const onSaved = (saved: Requirement) => {
    setSelected((current) => (current && current.id === saved.id ? saved : current));
    list.reload();
  };

  const selectedMatches = useMemo(() => matches.slice(0, 12), [matches]);

  return (
    <div className="page">
      <PageHeader
        title="Buyer requirements"
        subtitle={
          list.loading && !list.data
            ? "Loading buyer requirements…"
            : `${total.toLocaleString("en-IN")} requirement${total === 1 ? "" : "s"} · what your buyers and tenants are looking for`
        }
        actions={
          <>
            <Button variant="outline" icon={<RefreshCw size={14} />} onClick={list.reload} loading={list.loading}>
              Refresh
            </Button>
            <Button variant="primary" icon={<Plus size={15} />} onClick={openCreate}>
              Add requirement
            </Button>
          </>
        }
      />

      <div className="intel-toolbar" role="search" aria-label="Filter requirements">
        <div className="intel-toolbar-search">
          <SearchInput
            value={search}
            onChange={setSearch}
            placeholder="Search notes, localities, property types…"
          />
        </div>
        <Tabs
          items={[
            { value: "all", label: "All" },
            { value: "buy", label: "Buy" },
            { value: "rent", label: "Rent" },
          ]}
          value={intent}
          onChange={(value) => setIntent(value as "all" | "buy" | "rent")}
        />
        <div className="intel-filter">
          <span className="label" id="req-status-label">
            Status
          </span>
          <Select aria-labelledby="req-status-label" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All statuses</option>
            {REQUIREMENT_STATUSES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </div>
        <div className="intel-filter intel-filter-wide">
          <span className="label" id="req-locality-label">
            Locality
          </span>
          <input
            className="input"
            aria-labelledby="req-locality-label"
            placeholder="e.g. Kothrud"
            value={locality}
            list="req-locality-suggestions"
            onChange={(event) => setLocality(event.target.value)}
          />
          <datalist id="req-locality-suggestions">
            {(localitiesState.data ?? []).map((item) => (
              <option key={item.id} value={item.name} />
            ))}
          </datalist>
        </div>
        <div className="intel-filter intel-filter-budget">
          <span className="label" id="req-budget-min-label">
            Budget min
          </span>
          <input
            className="input"
            type="number"
            min={0}
            inputMode="numeric"
            placeholder="₹ min"
            aria-labelledby="req-budget-min-label"
            value={budgetMin}
            onChange={(event) => setBudgetMin(event.target.value)}
          />
        </div>
        <div className="intel-filter intel-filter-budget">
          <span className="label" id="req-budget-max-label">
            Budget max
          </span>
          <input
            className="input"
            type="number"
            min={0}
            inputMode="numeric"
            placeholder="₹ max"
            aria-labelledby="req-budget-max-label"
            value={budgetMax}
            onChange={(event) => setBudgetMax(event.target.value)}
          />
        </div>
        <div className="intel-filter">
          <span className="label" id="req-sort-label">
            Sort
          </span>
          <Select aria-labelledby="req-sort-label" value={sort} onChange={(event) => setSort(event.target.value)}>
            {REQUIREMENT_SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </div>
        {hasFilters ? (
          <Button variant="ghost" size="sm" className="intel-toolbar-reset" onClick={clearFilters}>
            Clear filters
          </Button>
        ) : null}
      </div>

      {list.error ? (
        <Card>
          <ErrorState message={list.error} onRetry={list.reload} />
        </Card>
      ) : list.loading && !list.data ? (
        <Card>
          <LoadingBlock label="Loading requirements…" rows={6} />
        </Card>
      ) : requirements.length === 0 ? (
        <Card>
          {hasFilters ? (
            <EmptyState
              icon={Target}
              title="No requirements match these filters"
              description="Try a different locality, budget or status."
              action={
                <Button variant="outline" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={Target}
              title="No buyer requirements yet"
              description="Add what your buyers are looking for, or let WhatsApp and call extraction create requirements automatically."
              action={
                <div className="row" style={{ justifyContent: "center" }}>
                  <Button variant="primary" icon={<Plus size={15} />} onClick={openCreate}>
                    Add requirement
                  </Button>
                  <Link to="/inbox" className="btn btn-outline" style={{ textDecoration: "none" }}>
                    <MessageSquare size={14} /> Open Inbox
                  </Link>
                </div>
              }
            />
          )}
        </Card>
      ) : isCompact ? (
        <div className="intel-req-cards">
          {requirements.map((requirement) => (
            <Card
              key={requirement.id}
              className="intel-req-card"
              onClick={() => setSelected(requirement)}
              role="button"
              tabIndex={0}
              onKeyDown={(event) => {
                if (event.target !== event.currentTarget) return;
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  setSelected(requirement);
                }
              }}
            >
              <div className="intel-req-card-top">
                <span className="avatar avatar-sm" aria-hidden>
                  <UserRound size={13} />
                </span>
                <div className="intel-req-card-main">
                  <div className="intel-req-name truncate">{requirement.contact_name || `Requirement #${requirement.id}`}</div>
                  <div className="cell-sub mono">{requirement.contact_phone || "No phone"}</div>
                </div>
                <div onClick={(event) => event.stopPropagation()}>
                  <Select
                    value={requirement.status}
                    aria-label="Requirement status"
                    onChange={(event) => void changeStatus(requirement, event.target.value)}
                    disabled={statusBusyId === requirement.id}
                    style={{ minWidth: 108 }}
                  >
                    {REQUIREMENT_STATUSES.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
              <div className="intel-req-facts">
                <Badge tone={intentTone(requirement.intent)}>{intentLabel(requirement.intent)}</Badge>
                <Badge tone="muted">{budgetLabel(requirement.budget_min, requirement.budget_max)}</Badge>
                {requirement.bhk.map((value) => (
                  <span key={value} className="reason-tag">
                    {formatBhk(value)}
                  </span>
                ))}
                {requirement.match_count > 0 ? (
                  <Badge tone={scoreToneClass(requirement.best_match_score)}>
                    {requirement.match_count} match{requirement.match_count === 1 ? "" : "es"}
                  </Badge>
                ) : (
                  <Badge tone="muted">No matches</Badge>
                )}
              </div>
              <div className="row-between">
                <span className="xs muted truncate" style={{ maxWidth: "70%" }}>
                  {requirement.localities.length ? requirement.localities.join(" · ") : "Any locality"}
                </span>
                <span className="xs muted">{relativeTime(requirement.updated_at || requirement.created_at)}</span>
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr>
                <th>Buyer</th>
                <th>Looking for</th>
                <th>Budget</th>
                <th>Urgency</th>
                <th>Matches</th>
                <th>Status</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              {requirements.map((requirement) => (
                <tr
                  key={requirement.id}
                  className="clickable"
                  onClick={() => setSelected(requirement)}
                  tabIndex={0}
                  onKeyDown={(event) => {
                    if (event.target !== event.currentTarget) return;
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      setSelected(requirement);
                    }
                  }}
                >
                  <td>
                    <div className="cell-main truncate" style={{ maxWidth: 170 }}>
                      {requirement.contact_name || `Requirement #${requirement.id}`}
                    </div>
                    <div className="cell-sub mono">{requirement.contact_phone || "No phone"}</div>
                  </td>
                  <td>
                    <div className="row gap-2 wrap">
                      <Badge tone={intentTone(requirement.intent)}>{intentLabel(requirement.intent)}</Badge>
                      {requirement.bhk.map((value) => (
                        <span key={value} className="reason-tag">
                          {formatBhk(value)}
                        </span>
                      ))}
                    </div>
                    <div className="cell-sub truncate" style={{ maxWidth: 280 }}>
                      {[
                        ...requirement.property_types.map(propertyTypeLabel),
                        ...requirement.localities,
                      ].join(" · ") || "Any property, any locality"}
                    </div>
                  </td>
                  <td className="num">
                    <div className="cell-main">{budgetLabel(requirement.budget_min, requirement.budget_max)}</div>
                    <div className="cell-sub">{areaRangeLabel(requirement.area_min_sqft, requirement.area_max_sqft)}</div>
                  </td>
                  <td>
                    <Badge tone={urgencyTone(requirement.urgency)}>{urgencyLabel(requirement.urgency)}</Badge>
                  </td>
                  <td>
                    <div className="row gap-2">
                      <Badge tone="muted">{requirement.match_count}</Badge>
                      {requirement.best_match_score !== null ? (
                        <Badge tone={scoreToneClass(requirement.best_match_score)}>
                          best {Math.round(requirement.best_match_score)}
                        </Badge>
                      ) : null}
                    </div>
                  </td>
                  <td onClick={(event) => event.stopPropagation()}>
                    <Select
                      value={requirement.status}
                      aria-label="Requirement status"
                      disabled={statusBusyId === requirement.id}
                      onChange={(event) => void changeStatus(requirement, event.target.value)}
                      style={{ minWidth: 108 }}
                    >
                      {REQUIREMENT_STATUSES.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </td>
                  <td className="num">
                    <div className="cell-main">{relativeTime(requirement.updated_at || requirement.created_at)}</div>
                    <div className="cell-sub">{formatDate(requirement.updated_at || requirement.created_at)}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {list.data && list.data.total > 0 ? (
        <div className="intel-pagination">
          <span className="intel-page-info">
            {total.toLocaleString("en-IN")} requirements · page {page} of {Math.max(1, pages)}
          </span>
          <div className="row gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={page <= 1 || list.loading}
              onClick={() => setPage((current) => Math.max(1, current - 1))}
            >
              Previous
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={page >= pages || list.loading}
              onClick={() => setPage((current) => current + 1)}
            >
              Next
            </Button>
          </div>
        </div>
      ) : null}

      {/* ---------------------------------------------------------- drawer */}
      <Drawer
        open={selected !== null}
        onClose={closeDrawer}
        title={selected?.contact_name || (selected ? `Requirement #${selected.id}` : "Requirement")}
        sub={
          selected
            ? `${intentLabel(selected.intent)} · ${selected.contact_phone || "No phone"} · updated ${relativeTime(selected.updated_at || selected.created_at)}`
            : undefined
        }
        footer={
          selected ? (
            <>
              <Button variant="outline" icon={<Pencil size={14} />} onClick={() => openEdit(selected)}>
                Edit requirement
              </Button>
              <Link
                to="/matches"
                className="btn btn-ghost"
                style={{ textDecoration: "none", marginLeft: "auto" }}
              >
                <Handshake size={14} /> All matches
              </Link>
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div>
            <div className="intel-req-drawer-summary">
              <Badge tone={intentTone(selected.intent)}>{intentLabel(selected.intent)}</Badge>
              <Badge tone={urgencyTone(selected.urgency)}>{urgencyLabel(selected.urgency)}</Badge>
              {selected.purpose ? <Badge tone="muted">{selected.purpose.replace(/_/g, " ")}</Badge> : null}
              <Badge tone="muted">Quality {formatPct(selected.quality_score)}</Badge>
              <div className="ml-auto" style={{ minWidth: 128 }}>
                <Select
                  value={selected.status}
                  aria-label="Requirement status"
                  disabled={statusBusyId === selected.id}
                  onChange={(event) => void changeStatus(selected, event.target.value)}
                >
                  {REQUIREMENT_STATUSES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <div className="intel-contact-card mt-2">
              <span className="avatar" aria-hidden>
                <UserRound size={16} />
              </span>
              <div className="intel-contact-main">
                <div className="strong">{selected.contact_name || "No contact linked"}</div>
                <div className="small muted mono">{selected.contact_phone || "No phone on file"}</div>
              </div>
              {selected.contact_phone ? (
                <a className="btn btn-outline btn-sm" style={{ textDecoration: "none" }} href={`tel:${selected.contact_phone}`}>
                  Call
                </a>
              ) : null}
              <Link to="/inbox" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
                Inbox
              </Link>
            </div>

            <div className="intel-match-facts mt-4">
              <span className="intel-match-fact">{budgetLabel(selected.budget_min, selected.budget_max)}</span>
              <span className="intel-match-fact">{areaRangeLabel(selected.area_min_sqft, selected.area_max_sqft)}</span>
              <span className="intel-match-fact">{bhkLabel(selected.bhk)}</span>
              {selected.furnishing ? (
                <span className="intel-match-fact">{selected.furnishing.replace(/_/g, " ")}</span>
              ) : null}
              {selected.property_types.map((type) => (
                <span key={type} className="intel-match-fact">
                  {propertyTypeLabel(type)}
                </span>
              ))}
            </div>

            <div className="mt-4">
              <div className="intel-match-label">Preferred localities</div>
              <div className="row wrap gap-2">
                {selected.localities.length === 0 ? (
                  <span className="small muted">Any locality in Pune.</span>
                ) : (
                  selected.localities.map((name) => (
                    <Badge key={name} tone="brand">
                      {name}
                    </Badge>
                  ))
                )}
              </div>
            </div>

            <div className="grid g-2 mt-4">
              <div>
                <KV label="Possession by" value={selected.possession_by ? formatDate(selected.possession_by) : "—"} />
                <KV label="Source" value={selected.source_channel || "manual"} />
              </div>
              <div>
                <KV label="AI confidence" value={confidenceText(selected.confidence)} />
                <KV label="Last matched" value={relativeTime(selected.last_matched_at)} />
              </div>
            </div>

            {selected.notes ? (
              <div className="mt-4">
                <div className="intel-match-label">Notes</div>
                <p className="small" style={{ color: "var(--ink-2)", whiteSpace: "pre-wrap" }}>
                  {selected.notes}
                </p>
              </div>
            ) : null}

            <div className="intel-subsection">
              <div className="intel-subsection-head">
                <span className="intel-subsection-title">
                  Matches {selected.match_count ? `· ${selected.match_count}` : ""}
                </span>
                <div className="intel-subsection-actions">
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<RefreshCw size={13} />}
                    loading={refreshing}
                    onClick={() => void refreshMatches()}
                  >
                    Refresh matches
                  </Button>
                </div>
              </div>

              {matchesError ? (
                <ErrorState message={matchesError} onRetry={() => void loadMatches(selected.id)} />
              ) : matchesLoading ? (
                <LoadingBlock label="Scoring listings against this requirement…" />
              ) : selectedMatches.length === 0 ? (
                <EmptyState
                  icon={Handshake}
                  title="Find matching listings"
                  description="No strong matches are stored for this requirement yet. Refresh to score active listings against it."
                  action={
                    <Button variant="primary" size="sm" icon={<RefreshCw size={13} />} loading={refreshing} onClick={() => void refreshMatches()}>
                      Find matching listings
                    </Button>
                  }
                />
              ) : (
                <div style={{ display: "grid", gap: 10 }}>
                  {selectedMatches.map((match) => (
                    <Card key={match.id} className="card-pad" style={{ padding: "12px 14px" }}>
                      <div className="row-between" style={{ alignItems: "flex-start", gap: 12 }}>
                        <div style={{ minWidth: 0 }}>
                          <button
                            type="button"
                            className="intel-link-btn"
                            onClick={() => setPeekPropertyId(match.property?.id ?? null)}
                            title="Open listing details"
                          >
                            {propertyTitle(match.property)}
                          </button>
                          <div className="small muted">
                            {[
                              match.property?.locality,
                              match.property ? propertyFacts(match.property) : null,
                              match.property?.price_inr ? formatPriceShort(match.property.price_inr) : null,
                            ]
                              .filter(Boolean)
                              .join(" · ") || "Listing details unavailable"}
                          </div>
                        </div>
                        <div className="row" style={{ gap: 10, flex: "none" }}>
                          <div style={{ textAlign: "right" }}>
                            <div className="strong" style={{ fontSize: 18, lineHeight: 1.1 }}>
                              {Math.round(match.score)}
                            </div>
                            <div className="xs muted">/100</div>
                          </div>
                          <StatusBadge value={match.status} />
                        </div>
                      </div>
                      <div className="mt-2">
                        <div className="intel-subscore" style={{ gridTemplateColumns: "1fr 34px", gap: 8 }}>
                          <span className="intel-subscore-label">Match score</span>
                          <span className="intel-subscore-value">{Math.round(match.score)}%</span>
                        </div>
                        <div style={{ marginTop: 4 }}>
                          <div
                            style={{ height: 6, borderRadius: 999, background: "var(--surface-3)", overflow: "hidden" }}
                            aria-hidden
                          >
                            <div
                              style={{
                                width: `${Math.max(0, Math.min(100, match.score))}%`,
                                height: "100%",
                                background:
                                  match.score >= 75 ? "var(--success)" : match.score >= 55 ? "var(--warn)" : "var(--danger)",
                                borderRadius: 999,
                              }}
                            />
                          </div>
                        </div>
                      </div>
                      <div className="mt-2">
                        <ReasonTags reasons={matchReasons(match)} max={5} />
                        {matchReasons(match).length > 0 ? (
                          <details style={{ marginTop: 6 }}>
                            <summary className="xs muted" style={{ cursor: "pointer" }}>
                              Why this score
                            </summary>
                            <div className="mt-2">
                              <ReasonDetails reasons={matchReasons(match)} />
                            </div>
                          </details>
                        ) : null}
                      </div>
                      <div className="mt-2">
                        <MatchActions match={match} onChanged={afterMatchChange} />
                      </div>
                    </Card>
                  ))}
                </div>
              )}
              <div className="xs muted mt-2">
                Sharing marks the match as shared. WhatsApp reply drafts are reviewed in Inbox — nothing is sent from this screen.
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <PropertyPeekDrawer propertyId={peekPropertyId} onClose={() => setPeekPropertyId(null)} />

      <RequirementFormModal
        open={formOpen}
        requirement={editing}
        localities={localitiesState.data ?? []}
        onClose={() => setFormOpen(false)}
        onSaved={onSaved}
      />
    </div>
  );
}

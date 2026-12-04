/** Buyer ↔ listing matches — explainable suggestions with a share workflow. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Handshake, MessageSquare, RefreshCw, Share2, Target } from "lucide-react";
import { api } from "../lib/api";
import type { Match } from "../lib/types";
import { formatBhk, formatPriceShort, relativeTime, statusLabel, toneFor } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingBlock,
  Modal,
  PageHeader,
  ProgressBar,
  ScoreRing,
  Select,
  Tabs,
  useToast,
} from "../components/ui";
import {
  MatchActions,
  PropertyPeekDrawer,
  ReasonDetails,
  ReasonTags,
  RequirementPeekDrawer,
  StatusBadge,
} from "../components/ui-intel/shared";
import {
  MATCH_STATUS_TABS,
  MIN_SCORE_OPTIONS,
  budgetLabel,
  bhkLabel,
  errorMessage,
  matchReasons,
  propertyTitle,
  propertyTypeLabel,
} from "../components/ui-intel/utils";
import "../components/ui-intel/intel.css";

const PAGE_SIZE = 20;

function mergeMatches(existing: Match[], incoming: Match[]): Match[] {
  const seen = new Set(existing.map((match) => match.id));
  const merged = [...existing];
  for (const match of incoming) {
    if (!seen.has(match.id)) {
      seen.add(match.id);
      merged.push(match);
    }
  }
  return merged;
}

export default function MatchesPage() {
  const toast = useToast();
  const [statusFilter, setStatusFilter] = useState("");
  const [minScore, setMinScore] = useState("");
  const [page, setPage] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);
  const [items, setItems] = useState<Match[]>([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestRef = useRef(0);
  const [shareMatch, setShareMatch] = useState<Match | null>(null);
  const [sharing, setSharing] = useState(false);
  const [peekPropertyId, setPeekPropertyId] = useState<number | null>(null);
  const [peekRequirementId, setPeekRequirementId] = useState<number | null>(null);

  useEffect(() => {
    const token = requestRef.current + 1;
    requestRef.current = token;
    const appending = page > 1;
    if (appending) setLoadingMore(true);
    else setLoading(true);
    setError(null);
    api.matches
      .list({
        status: statusFilter || undefined,
        min_score: minScore === "" ? 0 : Number(minScore),
        page,
        page_size: PAGE_SIZE,
      })
      .then((data) => {
        if (requestRef.current !== token) return;
        setItems((current) => (appending ? mergeMatches(current, data.items) : data.items));
        setTotal(data.total);
        setPages(data.pages);
      })
      .catch((err: unknown) => {
        if (requestRef.current !== token) return;
        setError(errorMessage(err));
      })
      .finally(() => {
        if (requestRef.current !== token) return;
        setLoading(false);
        setLoadingMore(false);
      });
  }, [statusFilter, minScore, page, reloadKey]);

  const changeStatusFilter = (value: string) => {
    setStatusFilter(value);
    setPage(1);
  };

  const changeMinScore = (value: string) => {
    setMinScore(value);
    setPage(1);
  };

  const reload = useCallback(() => {
    setPage(1);
    setReloadKey((key) => key + 1);
  }, []);

  const confirmShare = async () => {
    if (!shareMatch || sharing) return;
    setSharing(true);
    try {
      await api.matches.share(shareMatch.id);
      toast.success("Match marked as shared. Buyer replies are handled in Inbox — nothing was sent automatically.");
      setShareMatch(null);
      setReloadKey((key) => key + 1);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setSharing(false);
    }
  };

  const hasFilters = statusFilter !== "" || minScore !== "";
  const hasMore = pages > 0 && page < pages;

  return (
    <div className="page">
      <PageHeader
        title="Matches"
        subtitle={
          loading && items.length === 0
            ? "Loading buyer-listing matches…"
            : `${total.toLocaleString("en-IN")} match${total === 1 ? "" : "es"} · explainable suggestions for your buyers`
        }
        actions={
          <>
            <Button variant="outline" icon={<RefreshCw size={14} />} onClick={reload} loading={loading && items.length > 0}>
              Refresh
            </Button>
            <Link to="/requirements" className="btn btn-primary" style={{ textDecoration: "none" }}>
              <Target size={14} /> Requirements
            </Link>
          </>
        }
      />

      <div className="intel-toolbar" role="search" aria-label="Filter matches">
        <Tabs
          items={MATCH_STATUS_TABS.map((tab) => ({ value: tab.value, label: tab.label }))}
          value={statusFilter}
          onChange={changeStatusFilter}
        />
        <div className="intel-filter" style={{ minWidth: 132 }}>
          <span className="label" id="match-score-label">
            Minimum score
          </span>
          <Select
            aria-labelledby="match-score-label"
            value={minScore}
            onChange={(event) => changeMinScore(event.target.value)}
          >
            {MIN_SCORE_OPTIONS.map((option) => (
              <option key={option.value || "any"} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        </div>
        <div className="ml-auto row gap-2" style={{ alignSelf: "flex-end" }}>
          {hasFilters ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                changeStatusFilter("");
                changeMinScore("");
              }}
            >
              Clear filters
            </Button>
          ) : null}
          <span className="small muted">
            {items.length} of {total} loaded
          </span>
        </div>
      </div>

      {error ? (
        <Card>
          <ErrorState message={error} onRetry={reload} />
        </Card>
      ) : loading && items.length === 0 ? (
        <Card>
          <LoadingBlock label="Loading matches…" rows={5} />
        </Card>
      ) : items.length === 0 ? (
        <Card>
          {hasFilters ? (
            <EmptyState
              icon={Handshake}
              title="No matches with these filters"
              description="Try another status or lower the minimum score. New matches appear as listings and requirements are added."
              action={
                <Button
                  variant="outline"
                  onClick={() => {
                    changeStatusFilter("");
                    changeMinScore("");
                  }}
                >
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={Handshake}
              title="No matches yet — add buyer requirements and listings"
              description="Matches are generated automatically once you have active listings and buyer requirements. Refresh matches from a requirement to score listings immediately."
              action={
                <div className="row wrap" style={{ justifyContent: "center" }}>
                  <Link to="/requirements" className="btn btn-primary" style={{ textDecoration: "none" }}>
                    <Target size={14} /> Add requirements
                  </Link>
                  <Link to="/properties" className="btn btn-outline" style={{ textDecoration: "none" }}>
                    Browse listings
                  </Link>
                  <Link to="/inbox" className="btn btn-ghost" style={{ textDecoration: "none" }}>
                    <MessageSquare size={14} /> Open Inbox
                  </Link>
                </div>
              }
            />
          )}
        </Card>
      ) : (
        <div className="intel-match-list">
          {items.map((match) => {
            const property = match.property;
            const requirement = match.requirement;
            const reasons = matchReasons(match);
            return (
              <Card key={match.id} className="intel-match-card">
                <div>
                  <div className="intel-match-label">Listing</div>
                  <button
                    type="button"
                    className="intel-link-btn intel-match-title"
                    style={{ textAlign: "left", color: "var(--ink)" }}
                    onClick={() => setPeekPropertyId(property?.id ?? null)}
                    title="Open listing details"
                  >
                    {propertyTitle(property)}
                  </button>
                  <div className="intel-match-sub">
                    {[property?.code, property?.locality].filter(Boolean).join(" · ") || "Locality not recorded"}
                  </div>
                  <div className="intel-match-facts">
                    <Badge tone={property?.transaction_type === "rent" ? "blue" : "brand"}>
                      {statusLabel(property?.transaction_type)}
                    </Badge>
                    <span className="intel-match-fact">{formatPriceShort(property?.price_inr)}</span>
                    {property?.bhk ? <span className="intel-match-fact">{formatBhk(property.bhk)}</span> : null}
                    {property?.area_sqft ? (
                      <span className="intel-match-fact">{Math.round(property.area_sqft)} sq ft</span>
                    ) : null}
                    <span className="intel-match-fact">{propertyTypeLabel(property?.property_type)}</span>
                    {property?.status ? <Badge tone={toneFor(property.status)}>{statusLabel(property.status)}</Badge> : null}
                  </div>
                </div>

                <div className="intel-match-score">
                  <ScoreRing score={match.score} size={76} label="Match score" />
                  <div style={{ width: "100%" }}>
                    <ProgressBar
                      value={match.score}
                      tone={match.score >= 75 ? "var(--success)" : match.score >= 55 ? "var(--warn)" : "var(--danger)"}
                    />
                  </div>
                  <div className="intel-score-caption">Match score</div>
                  <StatusBadge value={match.status} />
                </div>

                <div className="intel-match-requirement">
                  <div className="intel-match-label">Requirement</div>
                  <button
                    type="button"
                    className="intel-link-btn intel-match-title"
                    style={{ textAlign: "left", color: "var(--ink)" }}
                    onClick={() => setPeekRequirementId(requirement?.id ?? null)}
                    title="Open requirement details"
                  >
                    {requirement?.contact_name || (requirement ? `Requirement #${requirement.id}` : "Requirement unavailable")}
                  </button>
                  <div className="intel-match-sub mono">{requirement?.contact_phone || "No phone on file"}</div>
                  <div className="intel-match-facts">
                    {requirement ? (
                      <>
                        <Badge tone={requirement.intent === "rent" ? "blue" : "brand"}>
                          {statusLabel(requirement.intent)}
                        </Badge>
                        <span className="intel-match-fact">
                          {budgetLabel(requirement.budget_min, requirement.budget_max)}
                        </span>
                        <span className="intel-match-fact">{bhkLabel(requirement.bhk)}</span>
                        <span className="intel-match-fact">
                          {requirement.localities.length ? requirement.localities.join(", ") : "Any locality"}
                        </span>
                      </>
                    ) : (
                      <span className="small muted">The buyer requirement was removed.</span>
                    )}
                  </div>
                </div>

                <div className="intel-match-reasons">
                  <ReasonTags reasons={reasons} max={6} />
                  {reasons.length > 0 ? (
                    <details>
                      <summary className="xs muted" style={{ cursor: "pointer" }}>
                        Why this score · {reasons.length} reason{reasons.length === 1 ? "" : "s"}
                      </summary>
                      <div className="mt-2">
                        <ReasonDetails reasons={reasons} />
                      </div>
                    </details>
                  ) : null}
                </div>

                <div className="intel-match-actions">
                  <MatchActions match={match} onChanged={reload} onShare={() => setShareMatch(match)} />
                  <span className="small muted ml-auto nowrap">Updated {relativeTime(match.created_at)}</span>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {hasMore ? (
        <div className="center mt-4">
          <Button variant="outline" onClick={() => setPage((current) => current + 1)} loading={loadingMore}>
            Load more matches
          </Button>
        </div>
      ) : null}

      <Modal
        open={shareMatch !== null}
        onClose={() => (sharing ? undefined : setShareMatch(null))}
        title="Share this match with the buyer"
        sub={
          shareMatch
            ? `${propertyTitle(shareMatch.property)} → ${shareMatch.requirement?.contact_name || "buyer requirement"}`
            : undefined
        }
        footer={
          <>
            <Button variant="ghost" onClick={() => setShareMatch(null)} disabled={sharing}>
              Cancel
            </Button>
            <Button variant="primary" icon={<Share2 size={14} />} loading={sharing} onClick={() => void confirmShare()}>
              Mark as shared
            </Button>
          </>
        }
      >
        {shareMatch ? (
          <div style={{ display: "grid", gap: 12 }}>
            <div className="intel-note">
              <MessageSquare size={15} style={{ flex: "none", marginTop: 1 }} />
              <div>
                Sharing marks this match as <strong>shared</strong> with the buyer&apos;s requirement. Buyer reply
                drafts — when AI replies are enabled — are reviewed in <Link to="/inbox">Inbox</Link>; nothing is sent
                automatically from this screen.
              </div>
            </div>
            <div className="intel-dup-head" style={{ border: "1px solid var(--border)", borderRadius: 9, padding: "10px 12px" }}>
              <div>
                <div className="strong">{propertyTitle(shareMatch.property)}</div>
                <div className="small muted">
                  {[shareMatch.property?.locality, formatPriceShort(shareMatch.property?.price_inr)]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              <div className="ml-auto">
                <Badge tone="brand">{Math.round(shareMatch.score)} match score</Badge>
              </div>
            </div>
            <div className="small muted">
              If AI replies are disabled, the match is still recorded as shared so you can follow up from Inbox or by
              phone.
            </div>
          </div>
        ) : null}
      </Modal>

      <PropertyPeekDrawer propertyId={peekPropertyId} onClose={() => setPeekPropertyId(null)} />
      <RequirementPeekDrawer requirementId={peekRequirementId} onClose={() => setPeekRequirementId(null)} />
    </div>
  );
}

/** Overview page — greeting, KPIs, charts, review nudges and activity. */
import { useEffect, useMemo } from "react";
import { Link } from "react-router-dom";
import {
  FlaskConical,
  RefreshCw,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { api } from "../lib/api";
import { useAsync } from "../lib/hooks";
import { relativeTime } from "../lib/format";
import { Badge, Button, Card, ErrorState, Skeleton } from "../components/ui";
import { asString, greetingForHour, kolkataNow } from "../components/ui-core/helpers";
import {
  ListingsChart,
  LocalityBars,
  MessagesChart,
  StatusDonut,
} from "../components/ui-core/DashboardCharts";
import {
  AttentionCard,
  KpiGrid,
  QualitySnapshotCard,
  RecentActivityCard,
  TopMatchesCard,
} from "../components/ui-core/DashboardSections";

export default function DashboardPage() {
  const summary = useAsync(() => api.dashboard.summary(), []);
  const health = useAsync(() => api.health(), []);
  const profile = useAsync(
    () => api.settings.get().then((response) => response.values).catch(() => null),
    [],
  );

  const { hour, dateLabel } = useMemo(() => kolkataNow(), []);
  const greeting = greetingForHour(hour);
  const ownerName = asString(profile.data?.owner_name).trim();
  const businessName = asString(profile.data?.business_name).trim() || "your property business";
  const firstName = ownerName.split(/\s+/)[0];

  const refreshAll = () => {
    summary.reload();
    health.reload();
    profile.reload();
  };

  // Auto-refresh every 60s, but only while the tab is visible.
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") summary.reload();
    }, 60_000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [summary.reload]);

  const data = summary.data;
  const initialLoading = summary.loading && !data;

  return (
    <div className="page">
      <Card
        pad
        style={{
          marginBottom: 16,
          background:
            "linear-gradient(135deg, var(--surface) 0%, color-mix(in srgb, var(--brand-soft) 55%, var(--surface)) 100%)",
        }}
      >
        <div className="row-between wrap" style={{ alignItems: "flex-start", gap: 16 }}>
          <div style={{ minWidth: 0 }}>
            <div className="row wrap" style={{ gap: 8, marginBottom: 8 }}>
              <span className="section-title" style={{ margin: 0 }}>
                {dateLabel} · Asia/Kolkata
              </span>
              {health.data?.demo_data ? (
                <Badge tone="accent" dot>
                  Demo data
                </Badge>
              ) : null}
              {health.data ? (
                <Badge tone={health.data.ai_mode === "deepseek" ? "brand" : "muted"} dot>
                  {health.data.ai_mode === "deepseek" ? "DeepSeek AI" : "Rules mode"}
                </Badge>
              ) : null}
            </div>
            <h1 className="page-title" style={{ fontSize: 27 }}>
              {greeting}
              {firstName ? `, ${firstName}` : ""}
            </h1>
            <div className="page-sub" style={{ maxWidth: 680 }}>
              Here's how {businessName} is doing in Pune today. Messages, listings, buyer requirements and data quality
              at a glance.
            </div>
          </div>
          <div className="row wrap" style={{ gap: 8 }}>
            <Link to="/simulator" className="btn btn-primary btn-sm" style={{ textDecoration: "none" }}>
              <FlaskConical size={14} /> Test console
            </Link>
            <Link to="/ask" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
              <Sparkles size={14} /> Ask data
            </Link>
            <Link to="/imports" className="btn btn-outline btn-sm" style={{ textDecoration: "none" }}>
              <UploadCloud size={14} /> Imports
            </Link>
            <Button
              variant="ghost"
              size="sm"
              icon={<RefreshCw size={13} />}
              onClick={refreshAll}
              loading={summary.loading}
            >
              Refresh
            </Button>
          </div>
        </div>
      </Card>

      {summary.error && !data ? (
        <Card>
          <ErrorState message={summary.error} onRetry={summary.reload} />
        </Card>
      ) : initialLoading ? (
        <DashboardSkeleton />
      ) : (
        <>
          {summary.error ? (
            <Card pad className="mb-4">
              <div className="row-between" style={{ gap: 10 }}>
                <span className="small" style={{ color: "var(--danger)" }}>
                  Could not refresh the overview: {summary.error}
                </span>
                <Button variant="outline" size="sm" onClick={summary.reload}>
                  Retry
                </Button>
              </div>
            </Card>
          ) : null}

          <KpiGrid kpis={data?.kpis ?? []} />

          <div className="split" style={{ marginTop: 16 }}>
            <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
                  gap: 14,
                }}
              >
                <ListingsChart data={data?.listings_7d ?? []} />
                <MessagesChart data={data?.messages_7d ?? []} />
                <StatusDonut data={data?.properties_by_status ?? []} />
                <LocalityBars data={data?.properties_by_locality ?? []} />
              </div>
            </div>

            <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
              <AttentionCard actions={data?.pending_actions ?? []} />
              <QualitySnapshotCard snapshot={data?.quality ?? null} />
              <TopMatchesCard matches={data?.top_matches ?? []} />
            </div>
          </div>

          <div style={{ marginTop: 16 }}>
            <RecentActivityCard items={data?.recent_activity ?? []} />
          </div>

          <div className="row-between wrap" style={{ marginTop: 18, gap: 10 }}>
            <span className="xs muted">
              Updated {relativeTime(data?.generated_at) || "just now"} · auto-refreshes every 60s while this tab is
              visible
            </span>
            <Link to="/settings" className="small">
              Configure the desk →
            </Link>
          </div>
        </>
      )}
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <>
      <KpiGrid kpis={[]} loading />
      <div className="split" style={{ marginTop: 16 }}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
            gap: 14,
          }}
        >
          {[0, 1, 2, 3].map((index) => (
            <Card key={index}>
              <div style={{ padding: 18 }}>
                <Skeleton height={12} width="45%" />
                <Skeleton height={170} width="100%" style={{ marginTop: 16 }} />
              </div>
            </Card>
          ))}
        </div>
        <div style={{ display: "grid", gap: 14 }}>
          {[0, 1].map((index) => (
            <Card key={index}>
              <div style={{ padding: 18 }}>
                <Skeleton height={12} width="55%" />
                {[0, 1, 2].map((row) => (
                  <Skeleton key={row} height={34} width="100%" style={{ marginTop: 12 }} />
                ))}
              </div>
            </Card>
          ))}
        </div>
      </div>
      <div style={{ marginTop: 16 }}>
        <Card>
          <div style={{ padding: 18 }}>
            <Skeleton height={12} width="35%" />
            {[0, 1, 2, 3, 4].map((row) => (
              <Skeleton key={row} height={36} width="100%" style={{ marginTop: 10 }} />
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}

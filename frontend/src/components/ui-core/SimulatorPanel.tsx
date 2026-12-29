/** Simulator result / transcript / history widgets shared by the three test modes. */
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  FileAudio,
  History,
  ImagePlus,
  Info,
  MessageSquare,
  Phone,
  RotateCcw,
  Send,
  Sparkles,
  type LucideIcon,
} from "lucide-react";
import type { IngestResponse } from "../../lib/types";
import { formatPct, relativeTime, titleCase, truncate } from "../../lib/format";
import { Badge, Button, Card, CardHeader, EmptyState, ProgressBar, Skeleton } from "../ui";
import { asNumber, asRecord, asString } from "./helpers";

export type SimKind = "message" | "audio" | "call" | "photo";

export type SimulatorSample = {
  title: string;
  text: string;
  from_number: string;
  contact_name?: string;
};

export type SimHistoryItem = {
  id: string;
  kind: SimKind;
  label: string;
  at: number;
  conversationId: number | null;
};

/* ----------------------------------------------------------------- helpers */

function intentTone(intent: string): string {
  switch (intent) {
    case "property_offer":
      return "green";
    case "requirement":
      return "blue";
    case "enquiry":
      return "amber";
    case "spam":
      return "red";
    default:
      return "muted";
  }
}

function languageLabel(value: string | null | undefined): string {
  switch (value) {
    case "en":
      return "English";
    case "hi":
      return "हिंदी · Hindi";
    case "mr":
      return "मराठी · Marathi";
    case "unknown":
      return "Language unknown";
    default:
      return value ? titleCase(value) : "Language unknown";
  }
}

function providerLabel(value: string): string {
  const normalized = value.toLowerCase();
  if (normalized.includes("deepseek")) return "DeepSeek";
  if (normalized.includes("heuristic") || normalized.includes("rules")) return "Built-in rules";
  if (normalized.includes("eleven")) return "ElevenLabs";
  if (normalized.includes("simulator")) return "Simulator";
  return titleCase(value);
}

function confidenceTone(value: number): string {
  if (value >= 0.75) return "var(--success)";
  if (value >= 0.5) return "var(--warn)";
  return "var(--danger)";
}

function describeDuplicate(value: Record<string, unknown>, index: number): string {
  const property = asRecord(value.property);
  const label =
    asString(property?.title) ||
    asString(property?.code) ||
    asString(value.title) ||
    asString(value.property_code) ||
    asString(value.label) ||
    `candidate ${index + 1}`;
  const score = asNumber(value.score, Number.NaN);
  return Number.isFinite(score) ? `${label} (${Math.round(score)}% similar)` : label;
}

/* ------------------------------------------------------------- result panel */

export function ResultPanel({ result, kind }: { result: IngestResponse; kind: SimKind }) {
  const payload = result.extracted;
  const intent = payload?.intent || "general";
  const rawConfidence = typeof payload?.confidence === "number" ? payload.confidence : 0;
  const confidence = rawConfidence > 1 ? rawConfidence / 100 : rawConfidence;
  const language = payload?.language || result.language || "unknown";
  const warnings = Array.from(
    new Set([...(result.warnings ?? []), ...(payload?.warnings ?? [])].map(String).filter(Boolean)),
  );
  const duplicates = result.duplicates ?? [];
  const reviewItems = result.review_item_ids ?? [];
  const matches = result.match_ids ?? [];
  const missing = payload?.missing_fields ?? [];

  return (
    <Card>
      <CardHeader
        title="Pipeline result"
        sub={
          result.message_id
            ? `Stored as message #${result.message_id}${result.conversation_id ? ` · conversation #${result.conversation_id}` : ""}`
            : result.call_id
              ? `Stored as call #${result.call_id}${result.conversation_id ? ` · conversation #${result.conversation_id}` : ""}`
              : kind === "call"
                ? "Call processed"
                : "Message processed"
        }
        actions={
          <Badge tone={intentTone(intent)} dot>
            {titleCase(intent) || "General"}
          </Badge>
        }
      />
      <div className="card-body" style={{ display: "grid", gap: 14 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          <Badge tone={result.ok ? "green" : "red"} dot>
            {result.ok ? "Processed" : "Not processed"}
          </Badge>
          <Badge tone="muted" dot>
            {languageLabel(language)}
          </Badge>
          {result.provider ? <Badge tone="brand">{providerLabel(result.provider)}</Badge> : null}
          {payload?.contact_name ? <Badge tone="blue">{payload.contact_name}</Badge> : null}
        </div>

        <div>
          <div className="row-between" style={{ gap: 8 }}>
            <span className="xs muted">Extraction confidence</span>
            <span className="xs strong num">{formatPct(confidence * 100)}</span>
          </div>
          <ProgressBar value={confidence * 100} tone={confidenceTone(confidence)} />
        </div>

        {payload?.summary ? (
          <div>
            <div className="label">What the desk understood</div>
            <p className="small" style={{ marginTop: 4 }}>
              {payload.summary}
            </p>
          </div>
        ) : (
          <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <Info size={15} style={{ color: "var(--muted)", flex: "none", marginTop: 2 }} />
            <span className="xs muted">
              No structured summary was produced. This usually means the message was general rather than a property
              offer or a buyer requirement.
            </span>
          </div>
        )}

        {missing.length ? (
          <div className="row wrap" style={{ gap: 5 }}>
            <span className="xs muted">Missing fields:</span>
            {missing.map((field) => (
              <span key={field} className="reason-tag">
                {titleCase(field)}
              </span>
            ))}
          </div>
        ) : null}

        <div className="row wrap" style={{ gap: 8 }}>
          {result.property_id ? (
            <Link to="/properties" className="btn btn-outline btn-sm">
              Property #{result.property_id} →
            </Link>
          ) : null}
          {result.requirement_id ? (
            <Link to="/requirements" className="btn btn-outline btn-sm">
              Requirement #{result.requirement_id} →
            </Link>
          ) : null}
          {result.conversation_id ? (
            <Link to={`/inbox/${result.conversation_id}`} className="btn btn-primary btn-sm">
              <MessageSquare size={13} /> Open in Inbox
            </Link>
          ) : null}
          {matches.length ? (
            <Link to="/matches" className="btn btn-outline btn-sm">
              {matches.length} match{matches.length === 1 ? "" : "es"} →
            </Link>
          ) : null}
        </div>

        {duplicates.length || reviewItems.length ? (
          <div
            className="card card-pad"
            style={{
              background: "var(--warn-soft)",
              borderColor: "color-mix(in srgb, var(--warn) 28%, var(--border))",
              boxShadow: "none",
            }}
          >
            <div className="row" style={{ gap: 7 }}>
              <AlertTriangle size={15} style={{ color: "var(--warn)", flex: "none" }} />
              <span className="small strong">Needs a human check</span>
            </div>
            {duplicates.length ? (
              <div className="small" style={{ marginTop: 4 }}>
                Possible duplicate{duplicates.length === 1 ? "" : "s"}:{" "}
                {duplicates.map((duplicate, index) => describeDuplicate(duplicate, index)).join("; ")}
              </div>
            ) : null}
            {reviewItems.length ? (
              <div className="small" style={{ marginTop: 4 }}>
                {reviewItems.length} review item{reviewItems.length === 1 ? "" : "s"} created (
                {reviewItems.map((id) => `#${id}`).join(", ")}) ·{" "}
                <Link to="/quality">open the review queue</Link>
              </div>
            ) : null}
          </div>
        ) : null}

        {result.reply_draft_id ? (
          <div className="card card-pad" style={{ boxShadow: "none" }}>
            <div className="row" style={{ gap: 7 }}>
              <Send size={14} style={{ color: "var(--brand)", flex: "none" }} />
              <span className="small strong">Reply draft #{result.reply_draft_id} is awaiting approval</span>
            </div>
            {payload?.reply_suggestion ? (
              <div className="small mt-2" style={{ whiteSpace: "pre-wrap" }}>
                {payload.reply_suggestion}
              </div>
            ) : null}
            <div className="xs muted mt-2">
              Review, edit and send it from the <Link to="/inbox">Inbox</Link> — nothing is sent automatically while
              approval is required.
            </div>
          </div>
        ) : null}

        {warnings.length ? (
          <div>
            <div className="xs muted" style={{ marginBottom: 4 }}>
              Processing warnings
            </div>
            <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
              {warnings.map((warning, index) => (
                <li key={`${warning}-${index}`}>{warning}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </Card>
  );
}

/* ---------------------------------------------------------------- transcript */

export function TranscriptBlock({ transcript }: { transcript: string | null }) {
  return (
    <Card>
      <CardHeader title="Transcript" sub={transcript ? "Speech-to-text output" : "No transcript"} />
      <div className="card-body">
        {transcript ? (
          <div className="small" style={{ whiteSpace: "pre-wrap" }}>
            {transcript}
          </div>
        ) : (
          <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <Info size={15} style={{ color: "var(--warn)", flex: "none", marginTop: 2 }} />
            <span className="small muted">
              No transcript was produced. This usually means no speech-to-text provider is configured. Add an
              ElevenLabs key in Settings, or paste what the customer said as a “transcript hint” and try again.
            </span>
          </div>
        )}
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ samples */

export function SampleChips({
  samples,
  onPick,
  loading = false,
}: {
  samples: SimulatorSample[];
  onPick: (sample: SimulatorSample) => void;
  loading?: boolean;
}) {
  if (loading) {
    return (
      <div className="row wrap" style={{ gap: 6 }}>
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} height={26} width={120} />
        ))}
      </div>
    );
  }
  if (samples.length === 0) return <div className="hint">No sample messages available — type one below.</div>;
  return (
    <div className="row wrap" style={{ gap: 6 }}>
      {samples.map((sample, index) => (
        <button
          key={`${sample.title}-${index}`}
          type="button"
          className="chip"
          title={sample.text}
          style={{ fontFamily: "inherit" }}
          onClick={() => onPick(sample)}
        >
          <Sparkles size={12} />
          {sample.title || truncate(sample.text, 32)}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ history */

function historyIcon(kind: SimKind): LucideIcon {
  if (kind === "audio") return FileAudio;
  if (kind === "call") return Phone;
  if (kind === "photo") return ImagePlus;
  return MessageSquare;
}

export function SimulatorHistory({ items, onReset }: { items: SimHistoryItem[]; onReset: () => void }) {
  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <History size={15} style={{ color: "var(--muted)" }} />
            This session
          </span>
        }
        sub={items.length ? `Last ${items.length} simulation${items.length === 1 ? "" : "s"} · kept in memory only` : "Nothing yet"}
        actions={
          <Button variant="outline" size="sm" icon={<RotateCcw size={13} />} onClick={onReset}>
            Reset simulator data
          </Button>
        }
      />
      {items.length === 0 ? (
        <EmptyState
          icon={History}
          title="No simulations yet"
          description="Send a WhatsApp message, a voice note or a call transcript above and it will appear here."
        />
      ) : (
        <div style={{ padding: "4px 10px" }}>
          {items.map((item) => {
            const Icon = historyIcon(item.kind);
            const row = (
              <div className="row" style={{ gap: 10, minWidth: 0, flex: 1 }}>
                <span className="integration-icon" style={{ width: 30, height: 30 }}>
                  <Icon size={15} />
                </span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="small strong truncate">{item.label}</div>
                  <div className="xs muted">
                    {titleCase(item.kind === "audio" ? "voice note" : item.kind === "photo" ? "photo message" : item.kind)} ·{" "}
                    {relativeTime(new Date(item.at).toISOString())}
                  </div>
                </div>
                {item.conversationId ? (
                  <span className="small nowrap" style={{ color: "var(--brand-2)" }}>
                    Inbox →
                  </span>
                ) : null}
              </div>
            );
            return item.conversationId ? (
              <Link
                key={item.id}
                to={`/inbox/${item.conversationId}`}
                className="list-row"
                style={{ textDecoration: "none", color: "inherit" }}
              >
                {row}
              </Link>
            ) : (
              <div key={item.id} className="list-row">
                {row}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------- empty */

export function ResultPlaceholder({ kind }: { kind: SimKind }) {
  const copy =
    kind === "audio"
      ? "Upload a voice note and the transcript plus extraction result will appear here."
      : kind === "call"
        ? "Process a simulated call transcript and its summary, extraction and matches will appear here."
        : kind === "photo"
          ? "Upload a photo with or without a caption and its extraction, property link and gallery status will appear here."
          : "Send a message and the intent, confidence, extraction and reply draft will appear here.";
  const icon =
    kind === "message"
      ? MessageSquare
      : kind === "audio"
        ? FileAudio
        : kind === "photo"
          ? ImagePlus
          : Phone;
  return (
    <Card>
      <EmptyState icon={icon} title="Nothing processed yet" description={copy} />
    </Card>
  );
}

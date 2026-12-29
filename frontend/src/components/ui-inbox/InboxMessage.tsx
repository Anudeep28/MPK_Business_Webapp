/** WhatsApp-style message thread, media rendering and the AI extraction card. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCheck,
  Clock,
  ExternalLink,
  FileText,
  Image as ImageIcon,
  ImagePlus,
  MapPin,
  Mic,
  Phone,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { api } from "../../lib/api";
import { formatTime, statusLabel, titleCase } from "../../lib/format";
import type { Extraction, Message } from "../../lib/types";
import { Badge, Button, EmptyState, ProgressBar, useToast } from "../ui";
import { SaveMediaToPropertyModal } from "./media/PropertyPickerModal";
import {
  asNumber,
  asRecord,
  asString,
  confidencePercent,
  dayKey,
  dayLabel,
  errorMessage,
  extractionChips,
  intentMeta,
  languageLabel,
  messageKindLabel,
} from "./inbox-utils";

/* ------------------------------------------------------------------ helpers */

function messageTimestamp(message: Message): string {
  return message.received_at || message.created_at || "";
}

function StatusMark({ status }: { status: string }) {
  const iconProps = { size: 12, "aria-hidden": true as const };
  switch ((status || "").toLowerCase()) {
    case "sent":
      return <Check {...iconProps} />;
    case "delivered":
      return <CheckCheck {...iconProps} />;
    case "read":
      return <CheckCheck {...iconProps} style={{ color: "var(--info)" }} />;
    case "failed":
      return <AlertCircle {...iconProps} style={{ color: "#ffb4b4" }} />;
    case "queued":
    case "pending":
      return <Clock {...iconProps} />;
    default:
      return null;
  }
}

/* -------------------------------------------------------------- extraction */

function ExtractionCard({
  extraction,
  messageId,
  onChanged,
}: {
  extraction: Extraction;
  messageId: number;
  onChanged: () => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const parsed = extraction.parsed;
  const needsReview = (extraction.status || "").toLowerCase() === "needs_review";
  const confidence = confidencePercent(extraction.confidence ?? parsed?.confidence ?? null);
  const language = languageLabel(parsed?.language ?? null);
  const intent = intentMeta(parsed?.intent ?? null);
  const chips = extractionChips(parsed);
  const missingFields = parsed?.missing_fields ?? [];
  const warnings = parsed?.warnings ?? [];
  const propertyId = asNumber(extraction.applied_property_id);
  const requirementId = asNumber(extraction.applied_requirement_id);

  const reextract = async () => {
    setBusy(true);
    try {
      const result = await api.inbox.extract(messageId);
      if (result.ok) {
        const created = result.property_id
          ? `Property #${result.property_id} updated`
          : result.requirement_id
            ? `Requirement #${result.requirement_id} updated`
            : "Extraction re-run";
        toast.success(created);
        if (result.warnings.length > 0) toast.info(result.warnings[0]);
      } else {
        toast.error(result.warnings[0] || "Extraction did not return a result");
      }
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="card"
      style={{
        marginTop: 7,
        padding: "10px 12px",
        width: "min(540px, 94%)",
        borderColor: needsReview ? "color-mix(in srgb, var(--warn) 45%, var(--border))" : undefined,
        background: needsReview ? "var(--warn-soft)" : "var(--surface)",
      }}
      aria-label="AI extraction"
    >
      <div className="row wrap" style={{ gap: 6 }}>
        <Sparkles size={14} style={{ color: "var(--brand)" }} aria-hidden />
        <span className="small strong">AI extraction</span>
        <Badge tone={intent.tone}>{intent.label}</Badge>
        {language ? <Badge tone="muted">{language}</Badge> : null}
        {needsReview ? <Badge tone="amber">Needs review</Badge> : null}
        {extraction.provider ? (
          <span className="xs muted" style={{ marginLeft: "auto" }}>
            {extraction.provider}
            {extraction.model ? ` · ${extraction.model}` : ""}
          </span>
        ) : null}
      </div>

      {confidence !== null ? (
        <div className="row" style={{ gap: 8, marginTop: 7 }}>
          <span className="xs muted nowrap">Confidence</span>
          <div style={{ width: 90 }}>
            <ProgressBar
              value={confidence}
              tone={confidence >= 75 ? "var(--success)" : confidence >= 50 ? "var(--warn)" : "var(--danger)"}
            />
          </div>
          <span className="xs muted num">{confidence}%</span>
        </div>
      ) : null}

      {parsed?.summary ? (
        <div className="small" style={{ marginTop: 7 }}>
          {parsed.summary}
        </div>
      ) : null}

      {chips.length > 0 ? (
        <div className="reason-list" style={{ marginTop: 8 }}>
          {chips.map((chip) => (
            <span key={chip} className="reason-tag">
              {chip}
            </span>
          ))}
        </div>
      ) : null}

      {missingFields.length > 0 ? (
        <div className="xs" style={{ marginTop: 7, color: "var(--warn)" }}>
          Missing: {missingFields.join(", ")}
        </div>
      ) : null}

      {warnings.map((warning) => (
        <div key={warning} className="xs row" style={{ marginTop: 5, color: "var(--warn)", alignItems: "flex-start", gap: 5 }}>
          <AlertTriangle size={12} style={{ marginTop: 2, flex: "none" }} aria-hidden />
          <span>{warning}</span>
        </div>
      ))}

      {extraction.error ? (
        <div className="xs row" style={{ marginTop: 5, color: "var(--danger)", alignItems: "flex-start", gap: 5 }}>
          <AlertCircle size={12} style={{ marginTop: 2, flex: "none" }} aria-hidden />
          <span>{extraction.error}</span>
        </div>
      ) : null}

      <div className="row wrap" style={{ gap: 6, marginTop: 9 }}>
        {propertyId ? (
          <Link className="btn btn-outline btn-sm" to={`/properties?property=${propertyId}`} style={{ textDecoration: "none" }}>
            Property #{propertyId} <ExternalLink size={12} aria-hidden />
          </Link>
        ) : null}
        {requirementId ? (
          <Link
            className="btn btn-outline btn-sm"
            to={`/requirements?requirement=${requirementId}`}
            style={{ textDecoration: "none" }}
          >
            Requirement #{requirementId} <ExternalLink size={12} aria-hidden />
          </Link>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          icon={<RefreshCw size={13} />}
          onClick={reextract}
          loading={busy}
          title="Run AI extraction on this message again"
        >
          Re-extract
        </Button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ bubble */

function MessageMediaActions({ message, onChanged }: { message: Message; onChanged: () => void }) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const attachments = message.property_attachments ?? [];
  const inbound = message.direction !== "outbound";
  const kind = (message.kind || "").toLowerCase();
  const mime = (message.media_mime || "").toLowerCase();
  const isImage = kind === "image" || mime.startsWith("image/");
  const attachable =
    inbound &&
    Boolean(message.media_path) &&
    (isImage || mime === "application/pdf" || kind === "document");

  if (attachments.length === 0 && !attachable) return null;

  return (
    <div className="message-media-link">
      {attachments.length > 0 ? (
        <>
          {isImage ? <ImageIcon size={12} aria-hidden /> : <FileText size={12} aria-hidden />}
          <span>{isImage ? "Saved to" : "On"}</span>
          {attachments.map((item, index) => (
            <span key={item.media_id}>
              {index > 0 ? <span className="muted">, </span> : null}
              <Link to={`/properties?property=${item.property_id}`}>
                {item.property_code || `Property #${item.property_id}`}
              </Link>
            </span>
          ))}
          {attachments.some((item) => item.is_cover) ? <span className="xs muted">(cover)</span> : null}
        </>
      ) : null}
      {attachments.length > 0 && attachable ? <span className="muted">·</span> : null}
      {attachable ? (
        <button type="button" className="message-save-media" onClick={() => setPickerOpen(true)}>
          <ImagePlus size={12} aria-hidden />{" "}
          {attachments.length > 0 ? "Add to another property" : "Save to property"}
        </button>
      ) : null}
      {pickerOpen ? (
        <SaveMediaToPropertyModal
          messageId={message.id}
          previewUrl={message.media_path ? api.media.url(message.media_path) : undefined}
          isImage={isImage}
          onClose={() => setPickerOpen(false)}
          onAttached={() => onChanged()}
        />
      ) : null}
    </div>
  );
}

function MessageBubble({ message, onChanged }: { message: Message; onChanged: () => void }) {
  const toast = useToast();
  const inbound = message.direction !== "outbound";
  const [showTranscript, setShowTranscript] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const kind = (message.kind || "text").toLowerCase();
  const mediaUrl = message.media_path ? api.media.url(message.media_path) : "";
  const language = languageLabel(message.transcript_language || message.language);
  const location = asRecord(message.location);
  const latitude = asNumber(location.latitude ?? location.lat);
  const longitude = asNumber(location.longitude ?? location.lng);
  const locationText =
    asString(location.name) || asString(location.address) || asString(location.label) || "Shared location";

  const transcribe = async () => {
    setTranscribing(true);
    try {
      const result = await api.inbox.transcribe(message.id);
      if (result.ok && result.transcript) {
        toast.success("Voice note transcribed");
        setShowTranscript(true);
        onChanged();
      } else {
        toast.error(result.error || "Could not transcribe this voice note");
      }
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setTranscribing(false);
    }
  };

  const transcriptionBlock =
    kind === "audio" || message.transcript ? (
      <div style={{ marginTop: 7 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          {language ? <Badge tone="muted">{language}</Badge> : null}
          {message.transcript ? (
            <button
              type="button"
              onClick={() => setShowTranscript((value) => !value)}
              style={{
                background: "transparent",
                border: 0,
                padding: 0,
                color: "inherit",
                font: "inherit",
                fontSize: 11.5,
                textDecoration: "underline",
                cursor: "pointer",
                opacity: 0.85,
              }}
              aria-expanded={showTranscript}
            >
              {showTranscript ? "Hide transcript" : "Show transcript"}
            </button>
          ) : kind === "audio" && message.media_path ? (
            <Button variant="ghost" size="sm" onClick={transcribe} loading={transcribing} icon={<Mic size={12} />}>
              Transcribe
            </Button>
          ) : (
            <span className="xs" style={{ opacity: 0.75 }}>
              No transcript yet
            </span>
          )}
          {message.transcript_provider ? (
            <span className="xs" style={{ opacity: 0.65 }}>
              via {message.transcript_provider}
            </span>
          ) : null}
        </div>
        {showTranscript && message.transcript ? (
          <div
            className="small"
            style={{
              marginTop: 6,
              padding: "7px 9px",
              borderRadius: 8,
              background: inbound ? "var(--surface-2)" : "rgba(255, 255, 255, 0.12)",
              whiteSpace: "pre-wrap",
            }}
          >
            {message.transcript}
          </div>
        ) : null}
      </div>
    ) : null;

  let body: React.ReactNode;
  switch (kind) {
    case "audio":
      body = (
        <>
          {mediaUrl ? (
            <audio controls preload="none" src={mediaUrl} aria-label="Voice note" style={{ width: "min(280px, 100%)", height: 34 }} />
          ) : (
            <span className="row" style={{ gap: 6 }}>
              <Mic size={14} aria-hidden /> Voice note
            </span>
          )}
          {message.body ? <div style={{ marginTop: 6 }}>{message.body}</div> : null}
          {transcriptionBlock}
          {message.media_duration_sec ? (
            <div className="bubble-meta">
              <span>{messageKindLabel(kind)}</span>
              <span>·</span>
              <span>{Math.round(message.media_duration_sec)}s</span>
            </div>
          ) : null}
        </>
      );
      break;
    case "image":
      body = (
        <>
          {mediaUrl ? (
            <a href={mediaUrl} target="_blank" rel="noreferrer">
              <img
                src={mediaUrl}
                alt={message.media_original_name || "Shared photo"}
                loading="lazy"
                style={{ maxWidth: "min(280px, 100%)", borderRadius: 10, display: "block" }}
              />
            </a>
          ) : (
            <span className="row" style={{ gap: 6 }}>
              <ImageIcon size={14} aria-hidden /> Photo
            </span>
          )}
          {message.body ? <div style={{ marginTop: 6 }}>{message.body}</div> : null}
        </>
      );
      break;
    case "document":
      body = (
        <>
          {mediaUrl ? (
            <a
              href={mediaUrl}
              target="_blank"
              rel="noreferrer"
              style={{ color: "inherit", display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <FileText size={15} aria-hidden /> {message.media_original_name || "Open document"}
            </a>
          ) : (
            <span className="row" style={{ gap: 6 }}>
              <FileText size={14} aria-hidden /> Document
            </span>
          )}
          {message.body ? <div style={{ marginTop: 6 }}>{message.body}</div> : null}
        </>
      );
      break;
    case "location":
      body = (
        <span className="row" style={{ gap: 6, alignItems: "flex-start" }}>
          <MapPin size={15} style={{ marginTop: 2, flex: "none" }} aria-hidden />
          <span>
            {latitude !== null && longitude !== null ? (
              <a
                href={`https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=17/${latitude}/${longitude}`}
                target="_blank"
                rel="noreferrer"
                style={{ color: "inherit", textDecoration: "underline" }}
              >
                {locationText}
              </a>
            ) : (
              locationText
            )}
            {message.body ? <div style={{ marginTop: 4 }}>{message.body}</div> : null}
          </span>
        </span>
      );
      break;
    case "call":
      body = (
        <>
          <span className="row" style={{ gap: 6 }}>
            <Phone size={14} aria-hidden /> Call
            {message.media_duration_sec ? <span className="xs">· {Math.round(message.media_duration_sec)}s</span> : null}
          </span>
          {message.body ? <div style={{ marginTop: 6 }}>{message.body}</div> : null}
          {transcriptionBlock}
        </>
      );
      break;
    default:
      body = (
        <>
          {message.body ? <span>{message.body}</span> : <span style={{ opacity: 0.75 }}>Empty message</span>}
          {mediaUrl ? (
            <div style={{ marginTop: 6 }}>
              <a href={mediaUrl} target="_blank" rel="noreferrer" style={{ color: "inherit", textDecoration: "underline" }}>
                Open attachment
              </a>
            </div>
          ) : null}
        </>
      );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: inbound ? "flex-start" : "flex-end" }}>
      <div className={`bubble ${inbound ? "in" : "out"}`}>
        {body}
        <div className="bubble-meta">
          <span>{formatTime(messageTimestamp(message))}</span>
          <span>·</span>
          <span>{messageKindLabel(message.kind)}</span>
          {message.language ? <span>· {languageLabel(message.language)}</span> : null}
          {!inbound ? (
            <>
              <span>·</span>
              <span className="row" style={{ gap: 3, display: "inline-flex" }} title={`Status: ${statusLabel(message.status)}`}>
                <StatusMark status={message.status} />
                <span>{statusLabel(message.status)}</span>
              </span>
            </>
          ) : null}
        </div>
        {message.error ? (
          <div className="xs" style={{ marginTop: 4, color: "#ffb4b4" }}>
            {message.error}
          </div>
        ) : null}
      </div>
      {inbound && message.extraction ? (
        <ExtractionCard extraction={message.extraction} messageId={message.id} onChanged={onChanged} />
      ) : null}
      <MessageMediaActions message={message} onChanged={onChanged} />
    </div>
  );
}

/* ------------------------------------------------------------------ thread */

export function MessageThread({
  conversationId,
  messages,
  onChanged,
}: {
  conversationId: number;
  messages: Message[];
  onChanged: () => void;
}) {
  const bodyRef = useRef<HTMLDivElement>(null);

  const groups = useMemo(() => {
    const grouped: { key: string; label: string; messages: Message[] }[] = [];
    for (const message of messages) {
      const key = dayKey(messageTimestamp(message));
      const current = grouped[grouped.length - 1];
      if (current && current.key === key) {
        current.messages.push(message);
      } else {
        grouped.push({ key, label: dayLabel(messageTimestamp(message)), messages: [message] });
      }
    }
    return grouped;
  }, [messages]);

  useEffect(() => {
    const element = bodyRef.current;
    if (!element) return;
    element.scrollTop = element.scrollHeight;
  }, [conversationId, messages.length]);

  return (
    <div className="thread-body" ref={bodyRef} aria-label="Message thread">
      {messages.length === 0 ? (
        <EmptyState
          icon={Mic}
          title="No messages yet"
          description="Messages, voice notes and call summaries will appear here once this conversation gets activity."
        />
      ) : (
        groups.map((group) => (
          <div key={group.key} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <div className="center" style={{ alignSelf: "center", margin: "2px 0 0" }}>
              <Badge tone="muted">{group.label}</Badge>
            </div>
            {group.messages.map((message) => (
              <MessageBubble key={message.id} message={message} onChanged={onChanged} />
            ))}
          </div>
        ))
      )}
    </div>
  );
}

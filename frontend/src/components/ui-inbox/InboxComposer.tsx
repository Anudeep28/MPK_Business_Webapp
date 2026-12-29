/** Reply composer with AI draft generation, approval and manual send. */
import { useState } from "react";
import { Archive, ArchiveRestore, Eye, RefreshCw, Send, Sparkles, Trash2, X } from "lucide-react";
import { api } from "../../lib/api";
import type { ReplyDraft } from "../../lib/types";
import { Badge, Button, Textarea, useToast } from "../ui";
import { errorMessage, languageLabel } from "./inbox-utils";

type Busy = "send" | "generate" | "regenerate" | "approve" | "discard" | null;

export function ReplyComposer({
  archived,
  lastInboundMessageId,
  existingDraft,
  onSend,
  onChanged,
  onReopen,
}: {
  archived: boolean;
  lastInboundMessageId: number | null;
  existingDraft: ReplyDraft | null;
  onSend: (text: string) => Promise<boolean>;
  onChanged: () => void;
  onReopen: () => void;
}) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<ReplyDraft | null>(null);
  const [draftBody, setDraftBody] = useState("");
  const [busy, setBusy] = useState<Busy>(null);

  const openDraft = (next: ReplyDraft) => {
    setDraft(next);
    setDraftBody(next.body || "");
  };

  const generate = async () => {
    if (lastInboundMessageId === null) {
      toast.info("There is no inbound message to reply to yet.");
      return;
    }
    setBusy("generate");
    try {
      const result = await api.inbox.reply(lastInboundMessageId);
      openDraft(result);
      toast.success("AI draft ready for review");
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const regenerate = async () => {
    if (lastInboundMessageId === null) return;
    setBusy("regenerate");
    try {
      if (draft) {
        try {
          await api.inbox.discardDraft(draft.id);
        } catch {
          /* an already-sent draft cannot be discarded; simply try again below */
        }
      }
      const result = await api.inbox.reply(lastInboundMessageId);
      openDraft(result);
      toast.success("Draft regenerated");
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const approve = async () => {
    if (!draft) return;
    const body = draftBody.trim();
    if (!body) {
      toast.error("The reply cannot be empty");
      return;
    }
    setBusy("approve");
    try {
      const message = await api.inbox.approveDraft(draft.id, body);
      if (message.status === "failed") {
        toast.error(message.error || "The reply could not be sent");
      } else {
        toast.success("Reply approved and sent");
      }
      setDraft(null);
      setDraftBody("");
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const discard = async () => {
    if (!draft) return;
    setBusy("discard");
    try {
      await api.inbox.discardDraft(draft.id);
      toast.info("Draft discarded");
      setDraft(null);
      setDraftBody("");
      onChanged();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const send = async () => {
    const body = text.trim();
    if (!body) return;
    setBusy("send");
    try {
      const sent = await onSend(body);
      if (sent) setText("");
    } finally {
      setBusy(null);
    }
  };

  if (archived) {
    return (
      <div className="composer">
        <div className="row wrap" style={{ justifyContent: "space-between", width: "100%" }}>
          <span className="small muted row" style={{ gap: 6 }}>
            <Archive size={14} aria-hidden /> This conversation is archived. Reopen it to reply.
          </span>
          <Button variant="outline" size="sm" icon={<ArchiveRestore size={14} />} onClick={onReopen}>
            Reopen conversation
          </Button>
        </div>
      </div>
    );
  }

  const draftPanel = draft ? (
    <div className="card" style={{ padding: 12, borderColor: "color-mix(in srgb, var(--brand) 35%, var(--border))" }}>
      <div className="row wrap" style={{ gap: 6, marginBottom: 8 }}>
        <Sparkles size={14} style={{ color: "var(--brand)" }} aria-hidden />
        <span className="small strong">AI reply draft</span>
        {draft.language ? <Badge tone="muted">{languageLabel(draft.language) || draft.language}</Badge> : null}
        {draft.provider ? <span className="xs muted">{draft.provider}{draft.model ? ` · ${draft.model}` : ""}</span> : null}
        <Button
          variant="ghost"
          size="sm"
          iconOnly
          icon={<X size={14} />}
          onClick={() => {
            setDraft(null);
            setDraftBody("");
          }}
          aria-label="Close draft without discarding"
          title="Close draft (keeps it pending)"
          style={{ marginLeft: "auto" }}
        />
      </div>
      <Textarea
        value={draftBody}
        onChange={(event) => setDraftBody(event.target.value)}
        rows={4}
        aria-label="Editable AI reply draft"
      />
      <div className="row wrap" style={{ gap: 6, marginTop: 8, justifyContent: "flex-end" }}>
        <Button
          variant="danger"
          size="sm"
          icon={<Trash2 size={13} />}
          onClick={discard}
          loading={busy === "discard"}
          disabled={busy !== null}
        >
          Discard
        </Button>
        <Button
          variant="outline"
          size="sm"
          icon={<RefreshCw size={13} />}
          onClick={regenerate}
          loading={busy === "regenerate"}
          disabled={busy !== null}
        >
          Regenerate
        </Button>
        <Button
          variant="primary"
          size="sm"
          icon={<Send size={13} />}
          onClick={approve}
          loading={busy === "approve"}
          disabled={busy !== null || !draftBody.trim()}
        >
          Approve &amp; send
        </Button>
      </div>
    </div>
  ) : null;

  return (
    <>
      {draftPanel ? (
        <div style={{ padding: "10px 14px 0", background: "var(--surface)", flex: "none" }}>{draftPanel}</div>
      ) : null}
      <div className="composer">
        <div className="composer-head">
          <span className="strong small">Reply</span>
          <span className="xs muted">Write below, or generate an AI draft — nothing sends until you press Send or approve a draft.</span>
        </div>
        <Textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              void send();
            }
          }}
          placeholder="Write a reply… (Ctrl+Enter to send)"
          aria-label="Reply message"
          maxLength={4000}
          rows={2}
        />
        <div className="composer-actions wrap">
          <Button
            variant="ghost"
            size="sm"
            icon={<Sparkles size={14} />}
            onClick={generate}
            loading={busy === "generate"}
            disabled={lastInboundMessageId === null || busy !== null}
            title={lastInboundMessageId === null ? "No inbound message to reply to yet" : "Draft a reply with AI"}
          >
            Generate AI reply
          </Button>
          {existingDraft && !draft ? (
            <Button variant="outline" size="sm" icon={<Eye size={14} />} onClick={() => openDraft(existingDraft)}>
              Review pending draft
            </Button>
          ) : null}
          <span className="xs muted" style={{ marginLeft: "auto" }}>
            {text.length}/4000
          </span>
          <Button
            variant="primary"
            size="sm"
            icon={<Send size={14} />}
            onClick={send}
            loading={busy === "send"}
            disabled={!text.trim() || busy !== null}
          >
            Send
          </Button>
        </div>
      </div>
    </>
  );
}

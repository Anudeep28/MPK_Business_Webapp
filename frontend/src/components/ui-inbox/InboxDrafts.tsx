/** Collapsible "Pending replies" banner shown above the message thread. */
import { useState } from "react";
import { Check, ChevronDown, ChevronUp, Pencil, Sparkles, Trash2 } from "lucide-react";
import { api } from "../../lib/api";
import { relativeTime } from "../../lib/format";
import type { ReplyDraft } from "../../lib/types";
import { Badge, Button, Textarea, useToast } from "../ui";
import { errorMessage, languageLabel } from "./inbox-utils";

type DraftBusy = { id: number; action: "approve" | "discard" | "save" } | null;

export function PendingReplies({
  drafts,
  loading,
  error,
  activeConversationId,
  onRefresh,
  onRetry,
  onOpenConversation,
  embedded = false,
}: {
  drafts: ReplyDraft[];
  loading: boolean;
  error: string | null;
  activeConversationId: number | null;
  onRefresh: () => void;
  onRetry: () => void;
  onOpenConversation: (id: number) => void;
  /** Render without the outer header (used inside the Drafts drawer). */
  embedded?: boolean;
}) {
  const toast = useToast();
  const [open, setOpen] = useState(true);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editBody, setEditBody] = useState("");
  const [busy, setBusy] = useState<DraftBusy>(null);

  if (loading && drafts.length === 0) return null;

  if (error && drafts.length === 0) {
    return (
      <div
        className="row-between wrap"
        style={{
          padding: "8px 16px",
          borderBottom: "1px solid var(--border)",
          background: "var(--surface)",
          flex: "none",
        }}
      >
        <span className="small muted">Pending replies could not load: {error}</span>
        <Button variant="outline" size="sm" onClick={onRetry}>
          Retry
        </Button>
      </div>
    );
  }

  if (drafts.length === 0) return null;

  const saveDraft = async (draft: ReplyDraft) => {
    const body = editBody.trim();
    if (!body) {
      toast.error("Draft body cannot be empty");
      return;
    }
    setBusy({ id: draft.id, action: "save" });
    try {
      await api.inbox.updateDraft(draft.id, { body });
      toast.success("Draft updated");
      setEditingId(null);
      onRefresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const approveDraft = async (draft: ReplyDraft) => {
    setBusy({ id: draft.id, action: "approve" });
    try {
      const message = await api.inbox.approveDraft(draft.id);
      if (message.status === "failed") {
        toast.error(message.error || "The reply could not be sent");
      } else {
        toast.success("Reply approved and sent");
      }
      onRefresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  const discardDraft = async (draft: ReplyDraft) => {
    setBusy({ id: draft.id, action: "discard" });
    try {
      await api.inbox.discardDraft(draft.id);
      toast.info("Draft discarded");
      onRefresh();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div
      style={{
        borderBottom: embedded ? "none" : "1px solid var(--border)",
        background: embedded ? "transparent" : "var(--surface)",
        flex: "none",
      }}
    >
      {!embedded ? (
        <div className="row-between" style={{ padding: "8px 14px" }}>
          <div className="row wrap" style={{ gap: 7 }}>
            <Sparkles size={14} style={{ color: "var(--accent)" }} aria-hidden />
            <span className="small strong">Pending replies</span>
            <Badge tone="amber">{drafts.length} awaiting approval</Badge>
            {!open ? <span className="xs muted">· Expand to review</span> : null}
          </div>
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            icon={open ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
            onClick={() => setOpen((value) => !value)}
            aria-label={open ? "Collapse pending replies" : "Expand pending replies"}
            aria-expanded={open}
            title={open ? "Collapse" : "Expand"}
          />
        </div>
      ) : null}

      {open || embedded ? (
        <div
          style={{
            maxHeight: embedded ? "none" : 240,
            overflow: embedded ? "visible" : "auto",
            padding: embedded ? 0 : "0 14px 10px",
            display: "grid",
            gap: 8,
          }}
        >
          {drafts.map((draft) => {
            const rowBusy = busy && busy.id === draft.id ? busy.action : null;
            const isActiveConversation = draft.conversation_id === activeConversationId;
            const editing = editingId === draft.id;
            const draftContact =
              draft.conversation_contact_name ||
              draft.conversation_contact_phone ||
              `Conversation #${draft.conversation_id}`;
            return (
              <div key={draft.id} className="card" style={{ padding: "10px 12px" }}>
                <div className="row wrap" style={{ gap: 6, marginBottom: 5, alignItems: "center" }}>
                  {isActiveConversation ? (
                    <>
                      <span className="small strong truncate" style={{ maxWidth: 210 }}>
                        {draftContact}
                      </span>
                      <Badge tone="brand">This conversation</Badge>
                    </>
                  ) : (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => onOpenConversation(draft.conversation_id)}
                      title={`Open conversation with ${draftContact}`}
                      style={{ paddingLeft: 4, paddingRight: 6 }}
                    >
                      {draftContact}
                    </Button>
                  )}
                  {draft.language ? <Badge tone="muted">{languageLabel(draft.language) || draft.language}</Badge> : null}
                  {draft.provider ? <span className="xs muted">{draft.provider}</span> : null}
                  <span className="xs muted" style={{ marginLeft: "auto" }}>
                    {relativeTime(draft.created_at)}
                  </span>
                </div>

                {editing ? (
                  <>
                    <Textarea
                      value={editBody}
                      onChange={(event) => setEditBody(event.target.value)}
                      rows={3}
                      aria-label="Edit reply draft"
                    />
                    <div className="row" style={{ gap: 6, marginTop: 7, justifyContent: "flex-end" }}>
                      <Button variant="ghost" size="sm" onClick={() => setEditingId(null)} disabled={rowBusy !== null}>
                        Cancel
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        icon={<Check size={13} />}
                        onClick={() => void saveDraft(draft)}
                        loading={rowBusy === "save"}
                        disabled={!editBody.trim()}
                      >
                        Save
                      </Button>
                    </div>
                  </>
                ) : (
                  <div className="row wrap" style={{ gap: 6, justifyContent: "space-between" }}>
                    <div className="small clamp-2" style={{ flex: "1 1 240px", minWidth: 0 }}>
                      {draft.body}
                    </div>
                    <div className="row" style={{ gap: 4, flex: "none" }}>
                      <Button
                        variant="ghost"
                        size="sm"
                        iconOnly
                        icon={<Pencil size={13} />}
                        onClick={() => {
                          setEditingId(draft.id);
                          setEditBody(draft.body);
                        }}
                        aria-label="Edit draft"
                        title="Edit draft"
                      />
                      <Button
                        variant="ghost"
                        size="sm"
                        iconOnly
                        icon={<Trash2 size={13} />}
                        onClick={() => void discardDraft(draft)}
                        loading={rowBusy === "discard"}
                        aria-label="Discard draft"
                        title="Discard draft"
                      />
                      <Button
                        variant="primary"
                        size="sm"
                        icon={<Check size={13} />}
                        onClick={() => void approveDraft(draft)}
                        loading={rowBusy === "approve"}
                        title="Approve and send"
                      >
                        Approve
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

/** Presentational chrome for the Inbox: overview bar, list rows and thread header. */
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  ArrowRight,
  CheckCheck,
  Clock,
  MessageSquare,
  RefreshCw,
  Sparkles,
  User,
} from "lucide-react";
import type { ConversationDetail, ConversationListItem, InboxStats } from "../../lib/types";
import { relativeTime, titleCase } from "../../lib/format";
import { Avatar, Badge, Button } from "../ui";
import { channelMeta, roleLabel, roleTone } from "./inbox-utils";

/* ----------------------------------------------------------- overview bar */

export function InboxOverviewBar({
  stats,
  loading,
  error,
  draftCount,
  onOpenDrafts,
  onRetry,
}: {
  stats: InboxStats | null;
  loading: boolean;
  error: string | null;
  draftCount: number;
  onOpenDrafts: () => void;
  onRetry: () => void;
}) {
  const value = (input: number | undefined | null) =>
    loading && input === undefined ? "…" : input === undefined || input === null ? "–" : input;
  const unread = stats?.unread_messages ?? 0;

  return (
    <div className="inbox-overview" role="group" aria-label="Inbox overview">
      <span className="inbox-overview-item">
        <MessageSquare size={13} aria-hidden />
        <strong>{value(stats?.open_conversations)}</strong> open conversations
      </span>
      <span className={`inbox-overview-item ${unread > 0 ? "is-unread" : ""}`}>
        {unread > 0 ? <span className="inbox-overview-dot" aria-hidden /> : null}
        <strong>{value(stats?.unread_messages)}</strong> unread
      </span>
      {draftCount > 0 ? (
        <button type="button" className="inbox-overview-drafts" onClick={onOpenDrafts}>
          <Sparkles size={13} aria-hidden />
          <strong>{draftCount}</strong> draft{draftCount === 1 ? "" : "s"} to review
          <ArrowRight size={13} aria-hidden />
        </button>
      ) : (
        <span className="inbox-overview-item inbox-overview-muted">No drafts waiting</span>
      )}
      <span className="inbox-overview-item inbox-overview-muted">
        <Clock size={13} aria-hidden /> {value(stats?.messages_today)} messages today
      </span>
      <span className="inbox-overview-item inbox-overview-muted">
        <Sparkles size={13} aria-hidden /> {value(stats?.ai_processed_today)} AI processed today
      </span>
      {error ? (
        <button type="button" className="inbox-overview-retry" onClick={onRetry}>
          Refresh stats
        </button>
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------- list row */

export function ConversationRow({
  item,
  active,
  onSelect,
}: {
  item: ConversationListItem;
  active: boolean;
  onSelect: (id: number) => void;
}) {
  const name = item.contact_name || item.contact_phone || `Contact #${item.contact_id}`;
  const channel = channelMeta(item.channel);
  const ChannelIcon = channel.icon;
  const role = roleLabel(item.contact_roles);
  const preview = item.last_message_preview || "No messages yet";
  const unread = Math.max(0, item.unread_count || 0);

  return (
    <div
      role="button"
      tabIndex={0}
      className={`chat-item ${active ? "active" : ""} ${unread > 0 ? "has-unread" : ""}`}
      onClick={() => onSelect(item.id)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect(item.id);
        }
      }}
      aria-current={active ? "true" : undefined}
      aria-label={`Open conversation with ${name}${unread > 0 ? `, ${unread} unread` : ""}`}
      style={{ cursor: "pointer" }}
    >
      <Avatar name={name} />
      <div className="chat-item-main">
        <div className="chat-item-top">
          <span className="chat-name truncate">{name}</span>
          <span className="chat-time">{relativeTime(item.last_message_at)}</span>
        </div>
        <div className="chat-preview-row">
          <span className="chat-preview" title={preview}>
            {preview}
          </span>
          {unread > 0 ? (
            <span className="chat-unread" aria-label={`${unread} unread messages`} title={`${unread} unread messages`}>
              {unread > 99 ? "99+" : unread}
            </span>
          ) : null}
        </div>
        <div className="chat-item-meta">
          <span className="chat-role">{role}</span>
          <span className="chat-meta-sep" aria-hidden>
            ·
          </span>
          <span className="row" style={{ gap: 4 }}>
            <ChannelIcon size={11} aria-hidden /> {channel.label}
          </span>
          {item.pending_reply ? (
            <>
              <span className="chat-meta-sep" aria-hidden>
                ·
              </span>
              <span className="chat-draft-flag" title="AI reply draft awaiting approval">
                <Sparkles size={10} aria-hidden /> Draft ready
              </span>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------ thread header */

export function ThreadHeader({
  conversation,
  busy,
  onMarkRead,
  onToggleArchive,
  onOpenContact,
  onRefresh,
  onBack,
}: {
  conversation: ConversationDetail;
  busy: "read" | "archive" | null;
  onMarkRead: () => void;
  onToggleArchive: () => void;
  onOpenContact: () => void;
  onRefresh: () => void;
  onBack: () => void;
}) {
  const contact = conversation.contact;
  const name = contact?.name || contact?.phone_e164 || contact?.phone_raw || `Contact #${conversation.contact_id}`;
  const phone = contact?.phone_e164 || contact?.phone_raw || null;
  const roles = contact?.roles || [];
  const channel = channelMeta(conversation.channel);
  const ChannelIcon = channel.icon;
  const archived = conversation.status === "archived";
  const unread = Math.max(0, conversation.unread_count || 0);

  return (
    <div className="thread-header">
      <Button
        variant="ghost"
        size="sm"
        iconOnly
        icon={<ArrowLeft size={16} />}
        className="mobile-only"
        onClick={onBack}
        aria-label="Back to conversations"
        title="Back to conversations"
      />
      <Avatar name={name} />
      <div className="thread-identity">
        <div className="inbox-pane-kicker">Open conversation</div>
        <div className="row wrap" style={{ gap: 6, alignItems: "center" }}>
          <strong className="thread-name truncate">{name}</strong>
          {roles.slice(0, 2).map((role) => (
            <Badge key={role} tone={roleTone(role)}>
              {titleCase(role)}
            </Badge>
          ))}
          <Badge tone={archived ? "muted" : channel.tone}>
            <ChannelIcon size={11} aria-hidden /> {archived ? "Archived" : channel.label}
          </Badge>
        </div>
        <div className="row wrap xs muted" style={{ gap: 7 }}>
          {phone ? <span>{phone}</span> : <span>No phone number on file</span>}
          {contact?.company ? <span>· {contact.company}</span> : null}
          {unread > 0 ? <span>· {unread} unread</span> : null}
          <span>· {conversation.messages.length} messages</span>
          {conversation.language ? <span>· {conversation.language.toUpperCase()}</span> : null}
        </div>
      </div>
      <div className="thread-actions">
        {unread > 0 ? (
          <Button
            variant="outline"
            size="sm"
            icon={<CheckCheck size={14} />}
            onClick={onMarkRead}
            loading={busy === "read"}
          >
            Mark read
          </Button>
        ) : null}
        <Button
          variant="outline"
          size="sm"
          icon={archived ? <ArchiveRestore size={14} /> : <Archive size={14} />}
          onClick={onToggleArchive}
          loading={busy === "archive"}
          title={archived ? "Reopen this conversation" : "Archive this conversation"}
        >
          {archived ? "Reopen" : "Archive"}
        </Button>
        <Button variant="ghost" size="sm" icon={<User size={14} />} onClick={onOpenContact} title="View contact details">
          Contact details
        </Button>
        <Button
          variant="ghost"
          size="sm"
          iconOnly
          icon={<RefreshCw size={15} />}
          onClick={onRefresh}
          aria-label="Refresh conversation"
          title="Refresh conversation"
        />
      </div>
    </div>
  );
}

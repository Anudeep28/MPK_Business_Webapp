/** Presentational chrome for the Inbox: stats strip, list rows and thread header. */
import {
  Archive,
  ArchiveRestore,
  ArrowLeft,
  CheckCheck,
  RefreshCw,
  Sparkles,
  User,
} from "lucide-react";
import type { ConversationDetail, ConversationListItem, InboxStats } from "../../lib/types";
import { relativeTime, titleCase } from "../../lib/format";
import { Avatar, Badge, Button, Card, Skeleton } from "../ui";
import { channelMeta, intentMeta, roleLabel, roleTone } from "./inbox-utils";

/* -------------------------------------------------------------- stats strip */

export function InboxStatsStrip({
  stats,
  loading,
  error,
  onRetry,
  narrow,
}: {
  stats: InboxStats | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  narrow: boolean;
}) {
  if (error && !stats) {
    return (
      <Card className="card-pad mb-4">
        <div className="row-between wrap">
          <span className="small muted">Inbox stats are unavailable: {error}</span>
          <Button variant="outline" size="sm" onClick={onRetry}>
            Retry
          </Button>
        </div>
      </Card>
    );
  }

  const items: { label: string; value: number | undefined }[] = [
    { label: narrow ? "Open" : "Open conversations", value: stats?.open_conversations },
    { label: narrow ? "Unread" : "Unread messages", value: stats?.unread_messages },
    { label: narrow ? "Drafts" : "Awaiting approval", value: stats?.awaiting_approval },
    { label: narrow ? "Today" : "Messages today", value: stats?.messages_today },
  ];
  if (!narrow) items.push({ label: "AI processed today", value: stats?.ai_processed_today });

  return (
    <div className="stat-strip mb-4" role="group" aria-label="Inbox summary">
      {items.map((item) => (
        <div key={item.label}>
          <div className="label">{item.label}</div>
          <div className="value">
            {loading && item.value === undefined ? (
              <Skeleton height={18} width={38} />
            ) : item.value === undefined ? (
              "—"
            ) : (
              item.value
            )}
          </div>
        </div>
      ))}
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
  const lastIntent = item.last_intent ? intentMeta(item.last_intent) : null;
  const unread = Math.max(0, item.unread_count || 0);

  return (
    <div
      role="button"
      tabIndex={0}
      className={`chat-item ${active ? "active" : ""}`}
      onClick={() => onSelect(item.id)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect(item.id);
        }
      }}
      aria-current={active ? "true" : undefined}
      aria-label={`Open conversation with ${name}`}
      style={{ cursor: "pointer" }}
    >
      <Avatar name={name} />
      <div className="chat-item-main" style={{ display: "grid", gap: 2, minWidth: 0 }}>
        <div className="row" style={{ gap: 6, minWidth: 0 }}>
          <span className="chat-name truncate" style={{ minWidth: 0, flex: 1 }}>
            {name}
          </span>
          <Badge tone={roleTone(item.contact_roles?.[0])}>{role}</Badge>
          <span className="chat-time">{relativeTime(item.last_message_at)}</span>
        </div>
        <div className="row" style={{ gap: 6, minWidth: 0, justifyContent: "space-between" }}>
          <span className="chat-preview" title={preview} style={{ minWidth: 0, flex: 1 }}>
            {preview}
          </span>
          {unread > 0 ? (
            <span aria-label={`${unread} unread messages`} title={`${unread} unread messages`}>
              <Badge tone="green">{unread > 99 ? "99+" : unread}</Badge>
            </span>
          ) : null}
        </div>
        <div className="row" style={{ gap: 5, minWidth: 0, flexWrap: "wrap" }}>
          <span className="row muted xs" style={{ gap: 4 }}>
            <ChannelIcon size={12} aria-hidden /> {channel.label}
          </span>
          {item.pending_reply ? (
            <span title="AI reply draft awaiting approval">
              <Badge tone="amber">
                <Sparkles size={10} /> Draft
              </Badge>
            </span>
          ) : null}
          {lastIntent ? (
            <span className="xs muted" title="Last detected intent">
              · {lastIntent.label}
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------- thread header */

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
      <div style={{ minWidth: 0, flex: 1 }}>
        <div className="row wrap" style={{ gap: 6 }}>
          <strong className="truncate" style={{ fontSize: 14, maxWidth: 260 }}>
            {name}
          </strong>
          {roles.slice(0, 2).map((role) => (
            <Badge key={role} tone={roleTone(role)}>
              {titleCase(role)}
            </Badge>
          ))}
          <Badge tone={archived ? "muted" : channel.tone}>
            <ChannelIcon size={11} aria-hidden /> {archived ? "Archived" : channel.label}
          </Badge>
          {unread > 0 ? <Badge tone="green">{unread} unread</Badge> : null}
        </div>
        <div className="row wrap xs muted" style={{ gap: 8 }}>
          {phone ? <span>{phone}</span> : <span>No phone number on file</span>}
          {contact?.company ? <span>· {contact.company}</span> : null}
          <span>· {conversation.messages.length} messages</span>
          {conversation.language ? <span>· {conversation.language.toUpperCase()}</span> : null}
        </div>
      </div>
      <div className="row" style={{ gap: 4, marginLeft: "auto", flexWrap: "wrap", justifyContent: "flex-end" }}>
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
        <Button
          variant="ghost"
          size="sm"
          iconOnly
          icon={<User size={15} />}
          onClick={onOpenContact}
          aria-label="View contact details"
          title="View contact details"
        />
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

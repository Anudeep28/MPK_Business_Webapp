/** Inbox — master/detail WhatsApp-style conversation workspace with AI extraction. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { FlaskConical, MessageSquare, RefreshCw, SearchX, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { useAsync, useDebouncedValue, useMediaQuery } from "../lib/hooks";
import {
  Badge,
  Button,
  Drawer,
  EmptyState,
  ErrorState,
  LoadingBlock,
  PageHeader,
  SearchInput,
  Skeleton,
  Tabs,
  useToast,
} from "../components/ui";
import { ConversationRow, InboxOverviewBar, ThreadHeader } from "../components/ui-inbox/InboxChrome";
import { InboxContactDrawer } from "../components/ui-inbox/InboxContactDrawer";
import { ReplyComposer } from "../components/ui-inbox/InboxComposer";
import { PendingReplies } from "../components/ui-inbox/InboxDrafts";
import { MessageThread } from "../components/ui-inbox/InboxMessage";
import { useConversationDetail, useConversationList } from "../components/ui-inbox/inbox-data";
import { errorMessage, INBOX_TABS, type InboxTab } from "../components/ui-inbox/inbox-utils";

function ConversationListSkeleton() {
  return (
    <div style={{ padding: 12, display: "grid", gap: 14 }} aria-hidden>
      {Array.from({ length: 6 }).map((_, index) => (
        <div key={index} className="row" style={{ gap: 10 }}>
          <Skeleton height={34} width={34} style={{ borderRadius: "50%", flex: "none" }} />
          <div style={{ flex: 1 }}>
            <Skeleton height={11} width={`${60 + (index % 3) * 8}%`} />
            <Skeleton height={9} width="88%" style={{ marginTop: 7 }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function InboxPage() {
  const params = useParams<{ conversationId?: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const isNarrow = useMediaQuery("(max-width: 1024px)");

  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 300);
  const [tab, setTab] = useState<InboxTab>("all");
  const [busy, setBusy] = useState<"read" | "archive" | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [draftsOpen, setDraftsOpen] = useState(false);
  const shellRef = useRef<HTMLDivElement>(null);

  const parsedRouteId = params.conversationId !== undefined ? Number(params.conversationId) : Number.NaN;
  const activeId = Number.isFinite(parsedRouteId) && parsedRouteId > 0 ? parsedRouteId : null;
  const invalidRoute = params.conversationId !== undefined && activeId === null;

  const list = useConversationList(debouncedSearch, tab);
  const detail = useConversationDetail(activeId);
  const stats = useAsync(() => api.inbox.stats(), []);
  const drafts = useAsync(() => api.inbox.drafts("draft"), []);

  const reloadAll = useCallback(() => {
    detail.reload();
    list.refresh();
    stats.reload();
    drafts.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detail.reload, list.refresh, stats.reload, drafts.reload]);

  const selectConversation = useCallback(
    (id: number) => {
      if (id === activeId) return;
      navigate(`/inbox/${id}`);
    },
    [activeId, navigate],
  );

  const backToList = useCallback(() => navigate("/inbox"), [navigate]);

  /* Auto-select the first conversation on desktop when the URL has no id. */
  useEffect(() => {
    if (activeId !== null || isNarrow || list.loading || list.items.length === 0) return;
    navigate(`/inbox/${list.items[0].id}`, { replace: true });
  }, [activeId, isNarrow, list.loading, list.items, navigate]);

  /* On mobile, bring the thread into view once a conversation is selected. */
  useEffect(() => {
    if (!isNarrow || activeId === null) return;
    shellRef.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [activeId, isNarrow]);

  const handleMarkRead = useCallback(async () => {
    if (activeId === null) return;
    setBusy("read");
    try {
      await api.inbox.markRead(activeId);
      toast.success("Conversation marked as read");
      reloadAll();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  }, [activeId, reloadAll, toast]);

  const handleToggleArchive = useCallback(async () => {
    if (activeId === null) return;
    const next = detail.data?.status === "archived" ? "open" : "archived";
    setBusy("archive");
    try {
      await api.inbox.updateConversation(activeId, { status: next });
      toast.success(next === "archived" ? "Conversation archived" : "Conversation reopened");
      reloadAll();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setBusy(null);
    }
  }, [activeId, detail.data?.status, reloadAll, toast]);

  const handleSend = useCallback(
    async (body: string): Promise<boolean> => {
      if (activeId === null) return false;
      try {
        const message = await api.inbox.sendMessage(activeId, body);
        if (message.status === "failed") {
          toast.error(message.error || "Message could not be sent — check the messaging provider");
          reloadAll();
          return false;
        }
        toast.success("Message sent");
        reloadAll();
        return true;
      } catch (error) {
        toast.error(errorMessage(error));
        return false;
      }
    },
    [activeId, reloadAll, toast],
  );

  const lastInboundMessageId = useMemo(() => {
    const messages = detail.data?.messages ?? [];
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index].direction === "inbound") return messages[index].id;
    }
    return null;
  }, [detail.data]);

  const conversation = detail.data;
  const filtered = search.trim().length > 0 || tab !== "all";
  const pendingDraftCount = drafts.data?.length ?? stats.data?.awaiting_approval ?? 0;

  /* The Drafts drawer closes itself once the last draft has been handled. */
  useEffect(() => {
    if (draftsOpen && !drafts.loading && Array.isArray(drafts.data) && drafts.data.length === 0) {
      setDraftsOpen(false);
    }
  }, [draftsOpen, drafts.loading, drafts.data]);

  return (
    <div className="page">
      <PageHeader
        title="Inbox"
        subtitle="Choose a chat on the left, read and reply on the right — AI extraction and reply drafts stay with each customer."
        actions={
          <Button variant="outline" size="sm" icon={<RefreshCw size={14} />} onClick={reloadAll} title="Refresh the inbox">
            Refresh
          </Button>
        }
      />

      <InboxOverviewBar
        stats={stats.data}
        loading={stats.loading}
        error={stats.error}
        draftCount={pendingDraftCount}
        onOpenDrafts={() => setDraftsOpen(true)}
        onRetry={stats.reload}
      />

      <div className={`chat-shell ${activeId !== null ? "detail-open" : ""}`} ref={shellRef}>
        <section className="chat-list" aria-label="Conversation list">
          <div className="chat-list-header">
            <div className="inbox-pane-head">
              <div>
                <div className="inbox-pane-kicker">Conversation list</div>
                <h2 className="inbox-pane-title">Conversations</h2>
                <div className="inbox-pane-hint">Choose a chat to open it on the right.</div>
              </div>
              <Badge tone="muted">{list.total}</Badge>
            </div>
            <SearchInput value={search} onChange={setSearch} placeholder="Search name, phone or message…" />
            <div style={{ overflowX: "auto", paddingBottom: 2 }}>
              <Tabs items={INBOX_TABS} value={tab} onChange={setTab} />
            </div>
            {filtered || list.loading ? (
              <div className="row-between">
                <span className="row xs muted" style={{ gap: 6 }}>
                  {list.loading ? <span className="spinner" style={{ width: 11, height: 11 }} /> : null}
                  {filtered
                    ? `${list.total} matching conversation${list.total === 1 ? "" : "s"}`
                    : "Refreshing…"}
                </span>
                {filtered ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setSearch("");
                      setTab("all");
                    }}
                  >
                    Clear filters
                  </Button>
                ) : null}
              </div>
            ) : null}
          </div>

          <div className="chat-items" style={{ flex: 1 }}>
            {list.loading && list.items.length === 0 ? (
              <ConversationListSkeleton />
            ) : list.error && list.items.length === 0 ? (
              <ErrorState message={list.error} onRetry={list.refresh} />
            ) : list.items.length === 0 ? (
              filtered ? (
                <EmptyState
                  icon={SearchX}
                  title="No conversations match"
                  description="Try a different search term or filter."
                  action={
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => {
                        setSearch("");
                        setTab("all");
                      }}
                    >
                      Clear filters
                    </Button>
                  }
                />
              ) : (
                <EmptyState
                  icon={MessageSquare}
                  title="No conversations yet"
                  description="Messages from WhatsApp, voice notes and calls will land here. Send yourself a test message to see the pipeline in action."
                  action={
                    <Link to="/simulator" className="btn btn-primary btn-sm" style={{ textDecoration: "none" }}>
                      <FlaskConical size={14} /> Open Test console
                    </Link>
                  }
                />
              )
            ) : (
              <>
                {list.items.map((item) => (
                  <ConversationRow
                    key={item.id}
                    item={item}
                    active={activeId === item.id}
                    onSelect={selectConversation}
                  />
                ))}
                {list.hasMore ? (
                  <div style={{ padding: 12 }}>
                    <Button variant="outline" size="sm" block onClick={list.loadMore} loading={list.loadingMore}>
                      Load more
                    </Button>
                  </div>
                ) : null}
                {list.error && list.items.length > 0 ? (
                  <div className="row-between" style={{ padding: "8px 12px" }}>
                    <span className="xs" style={{ color: "var(--danger)" }}>
                      Could not refresh the list: {list.error}
                    </span>
                    <Button variant="ghost" size="sm" onClick={list.refresh}>
                      Retry
                    </Button>
                  </div>
                ) : null}
              </>
            )}
          </div>
        </section>

        <section className="chat-thread" aria-label="Conversation">
          {invalidRoute ? (
            <EmptyState
              icon={MessageSquare}
              title="Conversation not available"
              description="The conversation id in this link is not a valid number."
              action={
                <Button variant="outline" size="sm" onClick={backToList}>
                  Back to inbox
                </Button>
              }
            />
          ) : activeId === null ? (
            <div className="inbox-guide">
              <div className="inbox-guide-icon">
                <MessageSquare size={24} />
              </div>
              <div className="inbox-pane-kicker">Conversation thread</div>
              <h3>Choose a conversation to get started</h3>
              <p>
                Pick a chat from the list on the left. Its messages, AI extraction card and reply box
                will open here.
              </p>
              <div className="inbox-guide-steps">
                <span>
                  <b>1</b> Choose a conversation
                </span>
                <span>
                  <b>2</b> Review the AI extraction
                </span>
                <span>
                  <b>3</b> Reply or approve a draft
                </span>
              </div>
              {pendingDraftCount > 0 ? (
                <Button
                  variant="outline"
                  size="sm"
                  icon={<Sparkles size={13} />}
                  onClick={() => setDraftsOpen(true)}
                >
                  Review {pendingDraftCount} pending draft{pendingDraftCount === 1 ? "" : "s"}
                </Button>
              ) : null}
            </div>
          ) : detail.loading && !conversation ? (
            <LoadingBlock label="Loading conversation…" />
          ) : detail.notFound ? (
            <EmptyState
              icon={SearchX}
              title="Conversation not found"
              description="It may have been deleted, or the link is wrong."
              action={
                <Button variant="outline" size="sm" onClick={backToList}>
                  Back to inbox
                </Button>
              }
            />
          ) : detail.error && !conversation ? (
            <ErrorState message={detail.error} onRetry={detail.reload} />
          ) : conversation ? (
            <>
              <ThreadHeader
                conversation={conversation}
                busy={busy}
                onMarkRead={handleMarkRead}
                onToggleArchive={handleToggleArchive}
                onOpenContact={() => setDrawerOpen(true)}
                onRefresh={detail.reload}
                onBack={backToList}
              />
              <MessageThread
                conversationId={conversation.id}
                messages={conversation.messages}
                onChanged={reloadAll}
              />
              <ReplyComposer
                archived={conversation.status === "archived"}
                lastInboundMessageId={lastInboundMessageId}
                existingDraft={conversation.draft}
                onSend={handleSend}
                onChanged={reloadAll}
                onReopen={() => {
                  void handleToggleArchive();
                }}
              />
            </>
          ) : (
            <LoadingBlock label="Loading conversation…" />
          )}
        </section>
      </div>

      {drawerOpen && conversation ? (
        <InboxContactDrawer
          conversation={conversation}
          onClose={() => setDrawerOpen(false)}
          onConversationUpdated={reloadAll}
        />
      ) : null}

      {draftsOpen ? (
        <Drawer
          open
          onClose={() => setDraftsOpen(false)}
          title="AI reply drafts"
          sub={
            pendingDraftCount > 0
              ? `${pendingDraftCount} draft${pendingDraftCount === 1 ? "" : "s"} waiting for your approval — edit, discard or approve & send.`
              : "Drafts waiting for your approval appear here."
          }
        >
          <PendingReplies
            drafts={drafts.data ?? []}
            loading={drafts.loading}
            error={drafts.error}
            activeConversationId={activeId}
            onRefresh={reloadAll}
            onRetry={drafts.reload}
            onOpenConversation={(id) => {
              setDraftsOpen(false);
              selectConversation(id);
            }}
            embedded
          />
        </Drawer>
      ) : null}
    </div>
  );
}

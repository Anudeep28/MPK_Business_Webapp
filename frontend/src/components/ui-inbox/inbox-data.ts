/** Data hooks for the Inbox screen (paginated conversation list + detail). */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../lib/api";
import type { ConversationDetail, ConversationListItem } from "../../lib/types";
import { errorMessage, type InboxTab } from "./inbox-utils";

const PAGE_SIZE = 25;

function conversationParams(query: string, tab: InboxTab, page: number): Record<string, string | number | boolean> {
  const params: Record<string, string | number | boolean> = { page, page_size: PAGE_SIZE };
  if (query.trim()) params.q = query.trim();
  if (tab === "unread") params.unread_only = true;
  if (tab === "open") params.status = "open";
  if (tab === "archived") params.status = "archived";
  return params;
}

export type ConversationListResult = {
  items: ConversationListItem[];
  total: number;
  loading: boolean;
  loadingMore: boolean;
  error: string | null;
  hasMore: boolean;
  loadMore: () => void;
  refresh: () => void;
};

/** Page-cached conversation list with "load more" support and debounced search. */
export function useConversationList(query: string, tab: InboxTab): ConversationListResult {
  const [items, setItems] = useState<ConversationListItem[]>([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const requestRef = useRef(0);

  useEffect(() => {
    const requestId = ++requestRef.current;
    setLoading(true);
    setLoadingMore(false);
    setError(null);
    api.inbox
      .conversations(conversationParams(query, tab, 1))
      .then((data) => {
        if (requestId !== requestRef.current) return;
        setItems(data.items);
        setTotal(data.total);
        setPages(data.pages);
        setPage(data.page);
      })
      .catch((err: unknown) => {
        if (requestId !== requestRef.current) return;
        setItems([]);
        setTotal(0);
        setPages(0);
        setError(errorMessage(err));
      })
      .finally(() => {
        if (requestId === requestRef.current) setLoading(false);
      });
  }, [query, tab, tick]);

  const loadMore = useCallback(() => {
    if (loadingMore || page >= pages) return;
    const requestId = requestRef.current;
    setLoadingMore(true);
    api.inbox
      .conversations(conversationParams(query, tab, page + 1))
      .then((data) => {
        if (requestId !== requestRef.current) return;
        setItems((previous) => [...previous, ...data.items]);
        setTotal(data.total);
        setPages(data.pages);
        setPage(data.page);
      })
      .catch((err: unknown) => {
        if (requestId === requestRef.current) setError(errorMessage(err));
      })
      .finally(() => {
        setLoadingMore(false);
      });
  }, [loadingMore, page, pages, query, tab]);

  const refresh = useCallback(() => setTick((value) => value + 1), []);

  return { items, total, loading, loadingMore, error, hasMore: page < pages, loadMore, refresh };
}

export type ConversationDetailResult = {
  data: ConversationDetail | null;
  loading: boolean;
  error: string | null;
  notFound: boolean;
  reload: () => void;
};

/** Single conversation with messages; keeps the previous data during a reload. */
export function useConversationDetail(id: number | null): ConversationDetailResult {
  const [data, setData] = useState<ConversationDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [tick, setTick] = useState(0);
  const loadedIdRef = useRef<number | null>(null);

  useEffect(() => {
    if (id === null) {
      loadedIdRef.current = null;
      setData(null);
      setError(null);
      setNotFound(false);
      setLoading(false);
      return;
    }
    if (loadedIdRef.current !== id) {
      loadedIdRef.current = null;
      setData(null);
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setNotFound(false);
    api.inbox
      .conversation(id)
      .then((result) => {
        if (cancelled) return;
        loadedIdRef.current = id;
        setData(result);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        loadedIdRef.current = null;
        setData(null);
        if (err instanceof ApiError && err.status === 404) {
          setNotFound(true);
        }
        setError(errorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [id, tick]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data, loading, error, notFound, reload };
}

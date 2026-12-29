/** Typed HTTP client. All server communication goes through this module. */
import type * as T from "./types";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export type QueryParams = Record<string, string | number | boolean | null | undefined>;

function qs(params?: QueryParams): string {
  if (!params) return "";
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function request<R>(path: string, init?: RequestInit): Promise<R> {
  let response: Response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...(init?.headers || {}),
      },
    });
  } catch (error) {
    throw new ApiError(0, "network_error", "Cannot reach the local server. Is it running?", String(error));
  }
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const envelope = body as { error?: { code?: string; message?: string; details?: unknown } } | null;
    const err = envelope?.error;
    throw new ApiError(
      response.status,
      err?.code || `http_${response.status}`,
      err?.message || response.statusText || "Request failed",
      err?.details,
    );
  }
  return body as R;
}

const get = <R>(path: string, params?: QueryParams) => request<R>(`${path}${qs(params)}`);
const post = <R>(path: string, body?: unknown) =>
  request<R>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
const patch = <R>(path: string, body?: unknown) =>
  request<R>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) });
const put = <R>(path: string, body?: unknown) =>
  request<R>(path, { method: "PUT", body: JSON.stringify(body ?? {}) });
const del = <R>(path: string) => request<R>(path, { method: "DELETE" });
const upload = <R>(path: string, form: FormData) => request<R>(path, { method: "POST", body: form });

export const api = {
  health: () => get<T.HealthResponse>("/api/health"),

  dashboard: {
    summary: () => get<T.DashboardSummary>("/api/dashboard/summary"),
  },

  properties: {
    list: (params?: QueryParams) => get<T.Page<T.PropertyListItem>>("/api/properties", params),
    get: (id: number) => get<T.PropertyDetail>(`/api/properties/${id}`),
    create: (data: Record<string, unknown>) => post<T.Property>("/api/properties", data),
    update: (id: number, data: Record<string, unknown>) => patch<T.Property>(`/api/properties/${id}`, data),
    remove: (id: number) => del<T.OkResponse>(`/api/properties/${id}`),
    verify: (id: number, verified: boolean, note?: string) =>
      post<T.Property>(`/api/properties/${id}/verify`, { verified, note }),
    media: (id: number) => get<T.PropertyMedia[]>(`/api/properties/${id}/media`),
    uploadMedia: (id: number, file: File) => {
      const form = new FormData();
      form.append("file", file);
      return upload<T.PropertyMedia>(`/api/properties/${id}/media`, form);
    },
    uploadMediaBulk: (id: number, files: File[]) => {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      return upload<T.PropertyMediaBulkResult>(`/api/properties/${id}/media/bulk`, form);
    },
    updateMedia: (id: number, mediaId: number, data: { caption?: string | null; is_cover?: boolean }) =>
      patch<T.PropertyMedia>(`/api/properties/${id}/media/${mediaId}`, data),
    deleteMedia: (id: number, mediaId: number) => del<T.OkResponse>(`/api/properties/${id}/media/${mediaId}`),
    attachMessages: (id: number, messageIds: number[]) =>
      post<T.PropertyMediaBulkResult>(`/api/properties/${id}/media/from-message`, { message_ids: messageIds }),
    matches: (id: number, limit = 10) =>
      get<Record<string, unknown>[]>(`/api/properties/${id}/matches`, { limit }),
    duplicates: (id: number) => get<Record<string, unknown>[]>(`/api/properties/${id}/duplicates`),
    merge: (masterId: number, mergeIds: number[], note?: string) =>
      post<T.MergeResult>("/api/properties/merge", { master_id: masterId, merge_ids: mergeIds, note }),
    options: () => get<T.PropertyOptions>("/api/properties/options"),
    exportUrl: (params?: QueryParams) => `/api/properties/export${qs(params)}`,
  },

  requirements: {
    list: (params?: QueryParams) => get<T.Page<T.Requirement>>("/api/requirements", params),
    get: (id: number) => get<T.Requirement>(`/api/requirements/${id}`),
    create: (data: Record<string, unknown>) => post<T.Requirement>("/api/requirements", data),
    update: (id: number, data: Record<string, unknown>) => patch<T.Requirement>(`/api/requirements/${id}`, data),
    remove: (id: number) => del<T.OkResponse>(`/api/requirements/${id}`),
    matches: (id: number, limit = 12) => get<T.Match[]>(`/api/requirements/${id}/matches`, { limit }),
    refreshMatches: (id: number) => post<T.Match[]>(`/api/requirements/${id}/refresh-matches`),
    options: () => get<Record<string, unknown>>("/api/requirements/options"),
  },

  matches: {
    list: (params?: QueryParams) => get<T.Page<T.Match>>("/api/matches", params),
    update: (id: number, data: { status?: string; owner_note?: string }) =>
      patch<T.Match>(`/api/matches/${id}`, data),
    share: (id: number) => post<T.Match>(`/api/matches/${id}/share`),
  },

  contacts: {
    list: (params?: QueryParams) => get<T.Page<T.ContactListItem>>("/api/contacts", params),
    get: (id: number) => get<T.ContactDetail>(`/api/contacts/${id}`),
    create: (data: Record<string, unknown>) => post<T.Contact>("/api/contacts", data),
    update: (id: number, data: Record<string, unknown>) => patch<T.Contact>(`/api/contacts/${id}`, data),
    remove: (id: number) => del<{ ok: boolean; message: string }>(`/api/contacts/${id}`),
    merge: (masterId: number, mergeIds: number[], note?: string) =>
      post<T.MergeResult>("/api/contacts/merge", { master_id: masterId, merge_ids: mergeIds, note }),
    timeline: (id: number, limit = 50) => get<T.ActivityItem[]>(`/api/contacts/${id}/timeline`, { limit }),
  },

  inbox: {
    stats: () => get<T.InboxStats>("/api/inbox/stats"),
    conversations: (params?: QueryParams) =>
      get<T.Page<T.ConversationListItem>>("/api/inbox/conversations", params),
    conversation: (id: number) => get<T.ConversationDetail>(`/api/inbox/conversations/${id}`),
    updateConversation: (id: number, data: { status?: string; owner_note?: string; subject?: string }) =>
      patch<T.Conversation>(`/api/inbox/conversations/${id}`, data),
    markRead: (id: number) => post<T.OkResponse>(`/api/inbox/conversations/${id}/read`),
    sendMessage: (id: number, body: string, kind = "text") =>
      post<T.Message>(`/api/inbox/conversations/${id}/messages`, { body, kind, send_now: true }),
    message: (id: number) => get<T.Message>(`/api/inbox/messages/${id}`),
    extract: (id: number, force = true) =>
      post<T.IngestResponse>(`/api/inbox/messages/${id}/extract`, { force }),
    transcribe: (id: number, transcript_hint?: string) =>
      post<T.TranscribeResponse>(`/api/inbox/messages/${id}/transcribe`, { transcript_hint }),
    reply: (id: number) => post<T.ReplyDraft>(`/api/inbox/messages/${id}/reply`),
    drafts: (status = "draft") => get<T.ReplyDraft[]>("/api/inbox/drafts", { status }),
    updateDraft: (id: number, data: { body?: string; language?: string }) =>
      patch<T.ReplyDraft>(`/api/inbox/drafts/${id}`, data),
    approveDraft: (id: number, body?: string, sendAudio = false) =>
      post<T.Message>(`/api/inbox/drafts/${id}/approve`, { body, send_audio: sendAudio }),
    discardDraft: (id: number) => post<T.OkResponse>(`/api/inbox/drafts/${id}/discard`),
  },

  calls: {
    list: (params?: QueryParams) => get<T.Page<T.Call>>("/api/calls", params),
    get: (id: number) => get<T.Call>(`/api/calls/${id}`),
    create: (data: Record<string, unknown>) => post<T.Call>("/api/calls", data),
    update: (id: number, data: Record<string, unknown>) => patch<T.Call>(`/api/calls/${id}`, data),
    summarize: (id: number, transcript?: string) =>
      post<T.Call>(`/api/calls/${id}/summarize`, { transcript }),
    transcribe: (id: number) => post<T.TranscribeResponse>(`/api/calls/${id}/transcribe`),
    initiate: (data: { to_number: string; contact_id?: number }) =>
      post<T.Call>("/api/calls/initiate", data),
  },

  quality: {
    overview: () => get<T.QualityOverview>("/api/quality/overview"),
    reviews: (params?: QueryParams) => get<T.Page<T.ReviewItem>>("/api/quality/reviews", params),
    resolve: (id: number, action: "resolve" | "dismiss", note?: string, resolution?: Record<string, unknown>) =>
      post<T.ReviewItem>(`/api/quality/reviews/${id}/resolve`, { action, note, resolution }),
    scan: (autoMerge = false) => post<T.QualityScanResult>("/api/quality/scan", { auto_merge: autoMerge }),
    runs: (params?: QueryParams) => get<T.Page<T.DataQualityRun>>("/api/quality/runs", params),
    duplicates: () => get<T.DuplicateGroup[]>("/api/quality/duplicates"),
  },

  ask: {
    ask: (question: string, maxRows = 200) =>
      post<T.AskResponse>("/api/ask", { question, max_rows: maxRows }),
    writePreview: (question: string) => post<T.WritePlanPreview>("/api/ask/write-preview", { question }),
    writeConfirm: (previewId: number) => post<T.WriteApplyResult>("/api/ask/write-confirm", { preview_id: previewId }),
    history: (params?: QueryParams) => get<T.Page<T.SqlQueryLog>>("/api/ask/history", params),
    schema: () => get<T.SchemaCatalog>("/api/ask/schema"),
    examples: () => get<{ question: string; label?: string }[]>("/api/ask/examples"),
    saved: () => get<T.SavedQuery[]>("/api/ask/saved"),
    save: (data: { name: string; question?: string; sql_text: string; chart?: string }) =>
      post<T.SavedQuery>("/api/ask/saved", data),
    removeSaved: (id: number) => del<T.OkResponse>(`/api/ask/saved/${id}`),
  },

  settings: {
    get: () => get<T.SettingsResponse>("/api/settings"),
    update: (values: Record<string, unknown>, secrets: Record<string, string> = {}, clearSecrets: string[] = []) =>
      put<T.SettingsResponse>("/api/settings", { values, secrets, clear_secrets: clearSecrets }),
    test: (kind: "llm" | "stt" | "tts" | "whatsapp") =>
      post<T.ProviderTestResult>("/api/settings/test", { kind }),
    system: () => get<T.SystemInfo>("/api/settings/system"),
    backup: () => post<T.BackupResult>("/api/settings/backup"),
    localities: () => get<T.Locality[]>("/api/settings/localities"),
    createLocality: (data: Record<string, unknown>) => post<T.Locality>("/api/settings/localities", data),
    updateLocality: (id: number, data: Record<string, unknown>) =>
      patch<T.Locality>(`/api/settings/localities/${id}`, data),
    removeLocality: (id: number) => del<T.Locality>(`/api/settings/localities/${id}`),
  },

  simulator: {
    message: (data: { text: string; from_number: string; contact_name?: string; channel?: string }) =>
      post<T.IngestResponse>("/api/simulator/message", data),
    audio: (data: { file: File; from_number: string; contact_name?: string; transcript_hint?: string }) => {
      const form = new FormData();
      form.append("file", data.file);
      form.append("from_number", data.from_number);
      if (data.contact_name) form.append("contact_name", data.contact_name);
      if (data.transcript_hint) form.append("transcript_hint", data.transcript_hint);
      return upload<T.IngestResponse>("/api/simulator/audio", form);
    },
    call: (data: Record<string, unknown>) => post<T.IngestResponse>("/api/simulator/call", data),
    photo: (data: { file: File; from_number: string; contact_name?: string; caption?: string }) => {
      const form = new FormData();
      form.append("file", data.file);
      form.append("from_number", data.from_number);
      if (data.contact_name) form.append("contact_name", data.contact_name);
      if (data.caption) form.append("caption", data.caption);
      return upload<T.IngestResponse>("/api/simulator/photo", form);
    },
    samples: () =>
      get<
        {
          id?: string;
          // The backend returns `label`; older UI code refers to `title`.
          label?: string;
          title?: string;
          language?: string;
          from_number: string;
          contact_name?: string;
          channel?: string;
          text: string;
        }[]
      >("/api/simulator/samples"),
    reset: () => post<T.OkResponse>("/api/simulator/reset"),
  },

  imports: {
    kinds: () => get<T.ImportKindInfo[]>("/api/imports/kinds"),
    history: (params?: QueryParams) => get<T.Page<T.ImportBatch>>("/api/imports/history", params),
    csv: (kind: string, file: File) => {
      const form = new FormData();
      form.append("file", file);
      return upload<T.ImportSummary>(`/api/imports/csv${qs({ kind })}`, form);
    },
    whatsappExport: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return upload<T.ImportSummary>("/api/imports/whatsapp-export", form);
    },
    templateUrl: (kind: string) => `/api/imports/template/${kind}`,
  },

  tasks: {
    list: (params?: QueryParams) => get<T.Page<T.Task>>("/api/tasks", params),
    create: (data: Record<string, unknown>) => post<T.Task>("/api/tasks", data),
    update: (id: number, data: Record<string, unknown>) => patch<T.Task>(`/api/tasks/${id}`, data),
    remove: (id: number) => del<T.OkResponse>(`/api/tasks/${id}`),
  },

  media: {
    inbox: (params?: QueryParams) => get<T.InboxMedia[]>("/api/media/inbox", params),
    upload: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return upload<{ ok: boolean; path: string; url: string; mime_type: string | null; size: number }>(
        "/api/media/upload",
        form,
      );
    },
    url: (path: string | null | undefined) => (path ? (path.startsWith("/") ? path : `/media/${path}`) : ""),
  },
};

export type Api = typeof api;

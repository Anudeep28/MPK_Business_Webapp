/** Shared API types (mirror of backend/app/schemas). */

export type Page<T> = {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type OkResponse = { ok: boolean; message: string };

export type NamedCount = { name: string; count: number; value?: number | null };
export type TimeSeriesPoint = { label: string; value: number };

export type HealthResponse = {
  status: string;
  app: string;
  version: string;
  environment: string;
  database: { status: string; dialect?: string; error?: string };
  ai_mode: string;
  time: string;
  demo_data: boolean;
};

/* ------------------------------------------------------------------ quality */
export type QualitySnapshot = {
  score: number;
  completeness: number;
  validity: number;
  uniqueness: number;
  freshness: number;
  total_properties: number;
  total_contacts: number;
  total_requirements: number;
  duplicates_open: number;
  integrity_open: number;
  missing_price: number;
  missing_area: number;
  missing_locality: number;
  unverified: number;
  last_run_at: string | null;
};

export type PropertyMini = {
  id: number;
  code: string | null;
  title: string | null;
  transaction_type: string | null;
  property_type: string | null;
  locality: string | null;
  price_inr: number | null;
  area_sqft: number | null;
  bhk: number | null;
  status: string | null;
};

export type DuplicateCandidate = { property: PropertyMini; score: number; reasons: string[] };
export type DuplicateGroup = {
  group_key: string;
  score: number;
  properties: DuplicateCandidate[];
  review_item_id: number | null;
};

export type IntegrityIssue = {
  rule: string;
  severity: string;
  entity_type: string;
  entity_id: number;
  label: string;
  message: string;
  field: string | null;
  suggested_value?: unknown;
};

export type ReviewItem = {
  id: number;
  kind: string;
  severity: string;
  status: string;
  title: string;
  detail: string | null;
  entity_type: string | null;
  entity_id: number | null;
  payload: Record<string, unknown> | null;
  resolution: Record<string, unknown> | null;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string | null;
  entity_label: string | null;
  duplicate_properties: PropertyMini[];
};

export type QualityOverview = {
  snapshot: QualitySnapshot;
  issues_by_rule: { rule: string; count: number; severity: string }[];
  issues_by_severity: Record<string, number>;
  duplicate_groups: DuplicateGroup[];
  recent_issues: IntegrityIssue[];
  /** Backend emits {label, date, listings, issues}; older shape used {added}. */
  trends: { label: string; date?: string; listings?: number; added?: number; issues?: number }[];
  open_tasks: Task[];
};

export type QualityScanResult = {
  run_id: number;
  duplicates_found: number;
  duplicate_groups: number;
  auto_merged: number;
  integrity_issues: number;
  review_items_created: number;
  score: number;
  duration_ms: number;
  message: string;
};

export type DataQualityRun = {
  id: number;
  started_at: string | null;
  finished_at: string | null;
  score: number | null;
  stats: Record<string, unknown> | null;
  findings_count: number;
  triggered_by: string;
};

/* -------------------------------------------------------------- dashboard */
export type Kpi = {
  key: string;
  label: string;
  value: number;
  suffix: string | null;
  delta_pct: number | null;
  hint: string | null;
  tone: string;
};

export type ActivityItem = {
  kind: string;
  title: string;
  subtitle: string | null;
  timestamp: string | null;
  ref_type: string | null;
  ref_id: number | null;
  badge: string | null;
};

export type ActionItem = {
  key: string;
  title: string;
  detail: string | null;
  count: number;
  href: string | null;
  tone: string;
};

export type DashboardSummary = {
  kpis: Kpi[];
  properties_by_status: NamedCount[];
  properties_by_locality: NamedCount[];
  requirements_by_intent: NamedCount[];
  source_mix: NamedCount[];
  messages_7d: TimeSeriesPoint[];
  listings_7d: TimeSeriesPoint[];
  recent_activity: ActivityItem[];
  pending_actions: ActionItem[];
  quality: QualitySnapshot | null;
  top_matches: Record<string, unknown>[];
  generated_at: string | null;
};

/* ---------------------------------------------------------------- property */
export type Property = {
  id: number;
  code: string | null;
  title: string | null;
  description: string | null;
  transaction_type: "sale" | "rent";
  property_type: string;
  status: string;
  city: string;
  locality: string | null;
  locality_norm: string | null;
  locality_id: number | null;
  pincode: string | null;
  address: string | null;
  landmark: string | null;
  latitude: number | null;
  longitude: number | null;
  area_sqft: number | null;
  area_input_value: number | null;
  area_input_unit: string | null;
  carpet_area_sqft: number | null;
  plot_area_sqft: number | null;
  bhk: number | null;
  bathrooms: number | null;
  balconies: number | null;
  floor_no: number | null;
  total_floors: number | null;
  floor_text: string | null;
  age_years: number | null;
  furnishing: string | null;
  parking: string | null;
  facing: string | null;
  ownership_type: string | null;
  availability: string | null;
  possession_date: string | null;
  price_inr: number | null;
  price_negotiable: boolean | null;
  price_per_sqft: number | null;
  deposit_inr: number | null;
  maintenance_inr: number | null;
  brokerage: string | null;
  price_notes: string | null;
  rera_id: string | null;
  survey_number: string | null;
  cts_number: string | null;
  khata_number: string | null;
  land_use: string | null;
  title_clear: boolean | null;
  legal_notes: string | null;
  amenities: string[];
  photos: { url?: string; caption?: string }[];
  notes: string | null;
  source_channel: string | null;
  source_label: string | null;
  source_contact_id: number | null;
  source_message_id: number | null;
  verified: boolean;
  verification_notes: string | null;
  confidence: number | null;
  quality_score: number | null;
  duplicate_of_id: number | null;
  last_seen_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type PropertyListItem = Property & {
  source_contact_name: string | null;
  photo_count: number;
  cover_photo_url: string | null;
  match_count: number;
};

export type PropertyDetail = Property & {
  media: PropertyMedia[];
  source_contact_name: string | null;
  duplicate_candidates: PropertyMini[];
  issues: string[];
};

export type PropertyMedia = {
  id: number;
  property_id: number;
  kind: string;
  path: string;
  mime_type: string | null;
  caption: string | null;
  url: string | null;
  original_name: string | null;
  size_bytes: number | null;
  source: string;
  source_message_id: number | null;
  source_contact_id: number | null;
  source_contact_name: string | null;
  conversation_id: number | null;
  auto_attached: boolean;
  is_cover: boolean;
  sort_order: number;
  created_at: string | null;
};

export type PropertyMediaBulkResult = {
  added: PropertyMedia[];
  duplicates: PropertyMedia[];
  errors: { filename: string | null; message: string }[];
};

export type InboxMedia = {
  message_id: number;
  conversation_id: number;
  contact_id: number | null;
  contact_name: string | null;
  contact_phone: string | null;
  provider: string | null;
  kind: string;
  media_url: string;
  media_original_name: string | null;
  media_mime: string | null;
  caption: string | null;
  received_at: string | null;
};

export type MessagePropertyAttachment = {
  media_id: number;
  property_id: number;
  property_code: string | null;
  property_title: string | null;
  kind: string;
  is_cover: boolean;
};

export type PropertyOptions = {
  transaction_types: string[];
  property_types: { value: string; label: string }[];
  statuses: string[];
  localities: string[];
  amenities: string[];
  furnishing: string[];
  availability: string[];
  sort_options: string[];
  city: string;
};

/* ------------------------------------------------------------ requirement */
export type Requirement = {
  id: number;
  contact_id: number | null;
  intent: "buy" | "rent";
  status: string;
  property_types: string[];
  localities: string[];
  pincodes: string[];
  budget_min: number | null;
  budget_max: number | null;
  area_min_sqft: number | null;
  area_max_sqft: number | null;
  bhk: number[];
  furnishing: string | null;
  floor_preference: string | null;
  facing_preference: string | null;
  parking_required: boolean | null;
  loan_required: boolean | null;
  possession_by: string | null;
  urgency: string | null;
  purpose: string | null;
  notes: string | null;
  language: string | null;
  confidence: number | null;
  quality_score: number | null;
  source_channel: string | null;
  source_message_id: number | null;
  contact_name: string | null;
  contact_phone: string | null;
  match_count: number;
  best_match_score: number | null;
  last_matched_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type Match = {
  id: number;
  property_id: number;
  requirement_id: number;
  score: number;
  reasons: { label?: string; detail?: string; impact?: number }[];
  status: string;
  shared_at: string | null;
  owner_note: string | null;
  created_at: string | null;
  property: PropertyMini | null;
  requirement: Requirement | null;
};

/* ----------------------------------------------------------------- contact */
export type Contact = {
  id: number;
  phone_e164: string | null;
  phone_raw: string | null;
  whatsapp_id: string | null;
  name: string | null;
  company: string | null;
  email: string | null;
  roles: string[];
  languages: string[];
  tags: string[];
  notes: string | null;
  status: string;
  source_channel: string | null;
  quality_score: number | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type ContactListItem = Contact & {
  property_count: number;
  requirement_count: number;
  open_conversations: number;
};

export type ContactDetail = {
  contact: Contact;
  properties: {
    id: number;
    code: string | null;
    title: string | null;
    transaction_type: string;
    property_type: string;
    locality: string | null;
    price_inr: number | null;
    status: string;
  }[];
  requirements: {
    id: number;
    intent: string;
    localities: string[];
    budget_min: number | null;
    budget_max: number | null;
    bhk: number[];
    status: string;
  }[];
  conversations: {
    id: number;
    channel: string;
    last_message_at: string | null;
    last_message_preview: string | null;
    unread_count: number;
  }[];
  calls: {
    id: number;
    direction: string;
    outcome: string | null;
    started_at: string | null;
    duration_sec: number | null;
    summary?: string | null;
  }[];
  stats: { property_count: number; requirement_count: number; conversation_count: number; call_count: number };
};

export type Locality = {
  id: number;
  city: string;
  name: string;
  aliases: string[];
  pincode: string | null;
  zone: string | null;
  latitude: number | null;
  longitude: number | null;
  ppsf_min: number | null;
  ppsf_max: number | null;
  is_active: boolean;
};

/* ------------------------------------------------------------------- inbox */
export type Extraction = {
  id: number;
  message_id: number | null;
  call_id: number | null;
  contact_id: number | null;
  kind: string;
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  parsed: ExtractionPayload | null;
  confidence: number | null;
  status: string;
  error: string | null;
  applied_property_id: number | null;
  applied_requirement_id: number | null;
  created_at: string | null;
};

export type ExtractedProperty = Record<string, unknown>;
export type ExtractedRequirement = Record<string, unknown>;

export type ExtractionPayload = {
  intent: string;
  language: string | null;
  summary: string | null;
  confidence: number;
  property: ExtractedProperty | null;
  requirement: ExtractedRequirement | null;
  contact_name: string | null;
  missing_fields: string[];
  warnings: string[];
  reply_suggestion: string | null;
};

export type Message = {
  id: number;
  conversation_id: number;
  contact_id: number | null;
  external_id: string | null;
  provider: string | null;
  direction: "inbound" | "outbound";
  kind: string;
  status: string;
  body: string | null;
  transcript: string | null;
  transcript_language: string | null;
  transcript_provider: string | null;
  media_path: string | null;
  media_mime: string | null;
  media_duration_sec: number | null;
  media_original_name: string | null;
  location: Record<string, unknown> | null;
  language: string | null;
  intent: string | null;
  error: string | null;
  received_at: string | null;
  created_at: string | null;
  extraction: Extraction | null;
  reply_draft: ReplyDraft | null;
  property_attachments?: MessagePropertyAttachment[];
};

export type Conversation = {
  id: number;
  contact_id: number;
  channel: string;
  subject: string | null;
  status: string;
  unread_count: number;
  last_message_at: string | null;
  last_message_preview: string | null;
  language: string | null;
  owner_note: string | null;
  created_at: string | null;
};

export type ConversationListItem = Conversation & {
  contact_name: string | null;
  contact_phone: string | null;
  contact_roles: string[];
  last_intent: string | null;
  pending_reply: boolean;
  message_count: number;
};

export type ConversationDetail = Conversation & {
  contact: Contact | null;
  messages: Message[];
  draft: ReplyDraft | null;
  linked_properties: { id: number; title: string | null; code: string | null; price_inr: number | null }[];
  linked_requirements: {
    id: number;
    intent: string;
    localities: string[];
    property_types?: string[];
    budget_min_inr?: number | null;
    budget_max_inr?: number | null;
    budget_max?: number | null;
  }[];
};

export type ReplyDraft = {
  id: number;
  conversation_id: number;
  contact_id: number | null;
  in_reply_to_message_id: number | null;
  body: string;
  language: string | null;
  provider: string | null;
  model: string | null;
  status: string;
  sent_message_id: number | null;
  error: string | null;
  created_at: string | null;
  conversation_contact_name?: string | null;
  conversation_contact_phone?: string | null;
};

export type InboxStats = {
  open_conversations: number;
  unread_messages: number;
  awaiting_approval: number;
  messages_today: number;
  ai_processed_today: number;
};

export type IngestResponse = {
  ok: boolean;
  message_id: number | null;
  conversation_id: number | null;
  contact_id: number | null;
  extracted: ExtractionPayload | null;
  property_id: number | null;
  requirement_id: number | null;
  review_item_ids: number[];
  match_ids: number[];
  reply_draft_id: number | null;
  duplicates: Record<string, unknown>[];
  warnings: string[];
  language: string | null;
  provider: string | null;
  call_id?: number | null;
  review_items?: number;
  transcript?: string | null;
  media_url?: string | null;
  media_path?: string | null;
  media_kind?: string | null;
  property_attachments?: MessagePropertyAttachment[];
};

/* ------------------------------------------------------------------- calls */
export type Call = {
  id: number;
  contact_id: number | null;
  conversation_id: number | null;
  provider: string;
  provider_call_id: string | null;
  direction: string;
  status: string;
  outcome: string | null;
  from_number: string | null;
  to_number: string | null;
  started_at: string | null;
  answered_at: string | null;
  ended_at: string | null;
  duration_sec: number | null;
  recording_path: string | null;
  transcript: string | null;
  language: string | null;
  summary: string | null;
  next_action: string | null;
  confidence: number | null;
  contact_name: string | null;
  contact_phone: string | null;
  created_at: string | null;
};

/* ------------------------------------------------------------------- tasks */
export type Task = {
  id: number;
  title: string;
  notes: string | null;
  status: string;
  priority: string;
  due_at: string | null;
  completed_at: string | null;
  contact_id: number | null;
  property_id: number | null;
  requirement_id: number | null;
  contact_name: string | null;
  created_at: string | null;
};

/* -------------------------------------------------------------- text-to-SQL */
export type QueryColumn = { name: string; type: string | null };
export type AskResponse = {
  question: string;
  sql: string;
  explanation: string | null;
  columns: QueryColumn[];
  rows: Record<string, unknown>[];
  row_count: number;
  truncated: boolean;
  duration_ms: number;
  log_id: number | null;
  provider: string | null;
  chart_hint: string | null;
  warnings: string[];
  blocked_reason: string | null;
};

export type WriteOperation = {
  op: "insert" | "update" | "delete";
  entity: "property" | "requirement" | "contact";
  id: number | null;
  values: Record<string, unknown>;
};

export type WritePlanPreview = {
  preview_id: number;
  question: string;
  plan: WriteOperation[];
  preview_rows: Record<string, unknown>[];
  summary: string;
  warnings: string[];
  requires_confirmation: boolean;
  expires_at: string | null;
};

export type WriteApplyResult = {
  ok: boolean;
  applied: number;
  results: Record<string, unknown>[];
  message: string;
  log_id: number | null;
};

export type SqlQueryLog = {
  id: number;
  question: string;
  sql_text: string | null;
  mode: string;
  status: string;
  row_count: number | null;
  duration_ms: number | null;
  error: string | null;
  explanation: string | null;
  created_at: string | null;
};

export type SavedQuery = {
  id: number;
  name: string;
  question: string | null;
  sql_text: string;
  chart: string | null;
  created_at: string | null;
};

export type SchemaCatalog = {
  tables: { name: string; description: string | null; columns: { name: string; type: string }[] }[];
  examples: { question: string; sql: string }[];
};

/* ---------------------------------------------------------------- settings */
export type SecretStatus = {
  label: string;
  is_set: boolean;
  masked: string;
  source: string;
  hint: string;
};

export type IntegrationStatus = { configured: boolean; provider: string; label: string };

export type SettingsResponse = {
  values: Record<string, unknown>;
  secrets: Record<string, SecretStatus>;
  integrations: Record<string, IntegrationStatus>;
  env_overrides: string[];
  app_version: string;
  database: string;
};

export type ProviderTestResult = {
  ok: boolean;
  kind: string;
  provider: string | null;
  message: string;
  latency_ms: number | null;
  sample: string | null;
  details: Record<string, unknown> | null;
};

export type SystemInfo = {
  app_version: string;
  environment: string;
  database_dialect: string;
  database_url_masked: string;
  data_dir: string;
  media_dir: string;
  tables: Record<string, number>;
  disk_free_mb: number | null;
  python_version: string;
};

export type BackupResult = { ok: boolean; path: string | null; bytes: number | null; message: string };

/* ----------------------------------------------------------------- imports */
export type ImportKindInfo = {
  kind: string;
  label: string;
  description: string;
  template_columns: string[];
};

export type ImportSummary = {
  batch_id: number;
  kind: string;
  status: string;
  total_rows: number;
  created_rows: number;
  updated_rows: number;
  skipped_rows: number;
  error_rows: number;
  errors: Record<string, unknown>[];
  message: string;
};

export type ImportBatch = {
  id: number;
  kind: string;
  filename: string | null;
  status: string;
  total_rows: number;
  created_rows: number;
  updated_rows: number;
  skipped_rows: number;
  error_rows: number;
  errors: Record<string, unknown>[] | null;
  created_at: string | null;
  finished_at: string | null;
};

/* ------------------------------------------------------------------- misc */
export type TranscribeResponse = {
  ok: boolean;
  transcript: string | null;
  language: string | null;
  provider: string | null;
  duration_ms: number | null;
  error: string | null;
};

export type MergeResult = {
  master_id: number;
  merged_ids: number[];
  merge_record_id: number;
  message: string;
};

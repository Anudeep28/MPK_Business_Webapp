/** Imports page — bring existing spreadsheets and WhatsApp chat exports in. */
import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  MessageSquare,
  UploadCloud,
} from "lucide-react";
import { api, ApiError } from "../lib/api";
import type { ImportBatch, ImportKindInfo, ImportSummary } from "../lib/types";
import { formatDateTime } from "../lib/format";
import { useAsync } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  Tabs,
  useToast,
} from "../components/ui";

type ImportTab = "properties" | "contacts" | "requirements" | "whatsapp_export";

const FALLBACK_KINDS: ImportKindInfo[] = [
  {
    kind: "properties",
    label: "Properties (listings)",
    description:
      "Import listings from a spreadsheet. Headers like 'Expected Price', 'Carpet Area', 'Rate', 'BHK' and 'Location' are understood; prices become rupees and areas become sq ft.",
    template_columns: ["title", "transaction_type", "property_type", "locality", "area", "bhk", "price", "contact_phone"],
  },
  {
    kind: "contacts",
    label: "Contacts",
    description: "Import buyers, sellers and brokers. Phone numbers are normalised to +91 format and duplicates are merged.",
    template_columns: ["name", "phone", "roles", "company", "languages", "notes"],
  },
  {
    kind: "requirements",
    label: "Buyer requirements",
    description: "Import what buyers/tenants are looking for. Budget text such as '1.2 Cr' is parsed automatically.",
    template_columns: ["intent", "contact_phone", "localities", "budget_min", "budget_max", "bhk", "urgency"],
  },
];

const TAB_META: Record<ImportTab, { icon: typeof FileSpreadsheet; title: string; hint: string }> = {
  properties: {
    icon: FileSpreadsheet,
    title: "Property listings (CSV)",
    hint: "One row per listing. Column names are matched flexibly; download the template if you want the exact headers.",
  },
  contacts: {
    icon: FileSpreadsheet,
    title: "Contacts (CSV)",
    hint: "One row per person or broker. Phone numbers may be in any common Indian format.",
  },
  requirements: {
    icon: FileSpreadsheet,
    title: "Buyer requirements (CSV)",
    hint: "One row per buyer/tenant requirement. Import contacts first so requirements can be linked by phone.",
  },
  whatsapp_export: {
    icon: MessageSquare,
    title: "WhatsApp chat export (.txt)",
    hint: "In WhatsApp: open the chat → More → Export chat → Without media, then upload the .txt file here.",
  },
};

export default function ImportsPage() {
  const toast = useToast();
  const [tab, setTab] = useState<ImportTab>("properties");
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<ImportSummary | null>(null);
  const [dragActive, setDragActive] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const kinds = useAsync(() => api.imports.kinds().catch(() => FALLBACK_KINDS), []);
  const history = useAsync(() => api.imports.history({ page_size: 10 }), []);

  const kindInfo = useMemo(() => {
    const found = kinds.data?.find((item) => item.kind === tab);
    return found || FALLBACK_KINDS.find((item) => item.kind === tab);
  }, [kinds.data, tab]);

  const meta = TAB_META[tab];
  const Icon = meta.icon;
  const isWhatsApp = tab === "whatsapp_export";

  function pickFile(selection: File | null) {
    if (!selection) return;
    const name = selection.name.toLowerCase();
    if (isWhatsApp && !name.endsWith(".txt")) {
      toast.error("WhatsApp exports must be a .txt file (export without media).");
      return;
    }
    if (!isWhatsApp && !name.endsWith(".csv")) {
      toast.error("Please choose a .csv file. Excel files can be saved as CSV first.");
      return;
    }
    setFile(selection);
    setResult(null);
  }

  async function upload() {
    if (!file) return;
    setUploading(true);
    setResult(null);
    try {
      const summary = isWhatsApp
        ? await api.imports.whatsappExport(file)
        : await api.imports.csv(tab, file);
      setResult(summary);
      const imported = summary.created_rows + summary.updated_rows;
      if (summary.error_rows > 0) {
        toast.info(`Imported ${imported} rows with ${summary.error_rows} problem row(s).`);
      } else {
        toast.success(`Imported ${imported} row(s) successfully.`);
      }
      history.reload();
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Import failed. Check the file format and try again.");
    } finally {
      setUploading(false);
    }
  }

  const targetHref = isWhatsApp ? "/inbox" : tab === "contacts" ? "/inbox" : `/${tab}`;

  return (
    <div className="page">
      <PageHeader
        title="Imports"
        subtitle="Bring in your existing spreadsheets and WhatsApp chat exports. Everything is normalised, deduplicated and checked exactly like data captured from live conversations."
        actions={
          <Link to="/simulator" className="btn btn-outline" style={{ textDecoration: "none" }}>
            <MessageSquare size={14} /> Use test console instead
          </Link>
        }
      />

      <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1.4fr) minmax(0, 1fr)", alignItems: "start" }}>
        <div>
          <Card>
            <CardHeader title="Upload a file" sub="CSV for sheets, TXT for WhatsApp exports" />
            <div className="card-body">
              <Tabs
                items={[
                  { value: "properties", label: "Properties" },
                  { value: "contacts", label: "Contacts" },
                  { value: "requirements", label: "Requirements" },
                  { value: "whatsapp_export", label: "WhatsApp export" },
                ]}
                value={tab}
                onChange={(value) => {
                  setTab(value);
                  setResult(null);
                  setFile(null);
                }}
              />

              <div className="mt-4" style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
                <div className="integration-icon" style={{ width: 40, height: 40 }}>
                  <Icon size={19} />
                </div>
                <div>
                  <div className="strong">{meta.title}</div>
                  <div className="hint" style={{ maxWidth: 640 }}>{meta.hint}</div>
                </div>
                {!isWhatsApp ? (
                  <a
                    className="btn btn-outline btn-sm ml-auto"
                    style={{ textDecoration: "none" }}
                    href={api.imports.templateUrl(tab)}
                    download
                  >
                    <Download size={14} /> Template
                  </a>
                ) : null}
              </div>

              {kindInfo?.description ? (
                <div className="small muted mt-4" style={{ lineHeight: 1.6 }}>{kindInfo.description}</div>
              ) : null}

              <div
                className={`dropzone ${dragActive ? "active" : ""}`}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragActive(true);
                }}
                onDragLeave={() => setDragActive(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragActive(false);
                  pickFile(event.dataTransfer.files?.[0] || null);
                }}
                onClick={() => inputRef.current?.click()}
                role="button"
                tabIndex={0}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") inputRef.current?.click();
                }}
              >
                <UploadCloud size={26} style={{ color: "var(--brand)" }} />
                <div className="strong" style={{ marginTop: 8 }}>
                  {file ? file.name : `Drop your ${isWhatsApp ? "WhatsApp .txt export" : ".csv file"} here`}
                </div>
                <div className="hint">
                  {file
                    ? `${(file.size / 1024).toFixed(1)} KB selected — review and click Import`
                    : "or click to browse files"}
                </div>
                <input
                  ref={inputRef}
                  type="file"
                  accept={isWhatsApp ? ".txt,text/plain" : ".csv,text/csv"}
                  style={{ display: "none" }}
                  onChange={(event) => pickFile(event.target.files?.[0] || null)}
                />
              </div>

              <div className="row mt-4" style={{ justifyContent: "flex-end" }}>
                {file ? (
                  <Button variant="ghost" onClick={() => setFile(null)} disabled={uploading}>
                    Clear
                  </Button>
                ) : null}
                <Button variant="primary" onClick={upload} loading={uploading} disabled={!file}>
                  {isWhatsApp ? "Import conversations" : "Import rows"}
                </Button>
              </div>

              {result ? <ImportResult summary={result} targetHref={targetHref} isWhatsApp={isWhatsApp} /> : null}
            </div>
          </Card>

          <Card className="mt-4">
            <CardHeader
              title="Recent imports"
              sub="Each upload is recorded with its row counts and errors"
              actions={
                <Button variant="ghost" size="sm" onClick={history.reload} loading={history.loading}>
                  Refresh
                </Button>
              }
            />
            <div className="card-body" style={{ padding: 0 }}>
              {history.error ? (
                <ErrorState message={history.error} onRetry={history.reload} />
              ) : history.data && history.data.items.length === 0 ? (
                <EmptyState
                  icon={FileText}
                  title="No imports yet"
                  description="Upload a CSV or a WhatsApp chat export above. Imported data goes through the same cleaning and review pipeline."
                />
              ) : (
                <div style={{ overflowX: "auto" }}>
                  <table className="data">
                    <thead>
                      <tr>
                        <th>When</th>
                        <th>Type</th>
                        <th>File</th>
                        <th className="num">Created</th>
                        <th className="num">Updated</th>
                        <th className="num">Skipped</th>
                        <th className="num">Errors</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(history.data?.items || []).map((batch: ImportBatch) => (
                        <tr key={batch.id}>
                          <td className="small nowrap">{formatDateTime(batch.created_at)}</td>
                          <td><Badge tone="muted">{batch.kind.replace(/_/g, " ")}</Badge></td>
                          <td className="small truncate" style={{ maxWidth: 220 }}>{batch.filename || "—"}</td>
                          <td className="num">{batch.created_rows}</td>
                          <td className="num">{batch.updated_rows}</td>
                          <td className="num">{batch.skipped_rows}</td>
                          <td className="num">{batch.error_rows}</td>
                          <td>
                            <Badge tone={batch.status === "completed" ? "green" : batch.status === "failed" ? "red" : "amber"}>
                              {batch.status}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </Card>
        </div>

        <div className="col" style={{ gap: 14 }}>
          <Card>
            <CardHeader title="Before you import" sub="A few minutes here saves cleanup later" />
            <div className="card-body col" style={{ gap: 12 }}>
              {[
                "Import contacts first — listings and requirements link to people by phone number.",
                "Prices can be written as 85 lakh, 1.25 Cr or 75,00,000; areas as sq ft, guntha, acre or sqm.",
                "Column order does not matter. Unrecognised columns are ignored safely.",
                "Duplicate listings are detected automatically; you can merge them on the Properties or Data quality screens.",
                "WhatsApp exports are limited to 300 messages per file and run extraction on inbound messages.",
              ].map((text) => (
                <div key={text} className="row" style={{ alignItems: "flex-start", gap: 8 }}>
                  <CheckCircle2 size={15} style={{ color: "var(--success)", marginTop: 2, flex: "none" }} />
                  <span className="small" style={{ lineHeight: 1.55 }}>{text}</span>
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <CardHeader title="Exporting from WhatsApp" />
            <div className="card-body col" style={{ gap: 8 }}>
              <div className="small" style={{ lineHeight: 1.7 }}>
                1. Open the chat on the phone.
                <br />
                2. Tap <em>More → Export chat</em>.
                <br />
                3. Choose <em>Without media</em>.
                <br />
                4. Save or share the <code>.txt</code> file, then upload it here.
              </div>
              <div className="hint">
                Group chats are supported. Messages from you appear as outbound; the other participants become contacts.
              </div>
            </div>
          </Card>

          <Card>
            <CardHeader title="Need a starting point?" />
            <div className="card-body">
              <div className="small muted" style={{ lineHeight: 1.6 }}>
                Download a template, fill a few rows, and import to see how the app cleans the data. Or use the{" "}
                <Link to="/simulator">test console</Link> to simulate live messages instead.
              </div>
              <div className="row mt-4 wrap">
                <a className="btn btn-outline btn-sm" href={api.imports.templateUrl("properties")} download style={{ textDecoration: "none" }}>
                  <Download size={13} /> Properties template
                </a>
                <a className="btn btn-outline btn-sm" href={api.imports.templateUrl("contacts")} download style={{ textDecoration: "none" }}>
                  <Download size={13} /> Contacts template
                </a>
              </div>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

function ImportResult({
  summary,
  targetHref,
  isWhatsApp,
}: {
  summary: ImportSummary;
  targetHref: string;
  isWhatsApp: boolean;
}) {
  const ok = summary.error_rows === 0;
  return (
    <div
      className="card mt-4"
      style={{
        borderColor: ok ? "color-mix(in srgb, var(--success) 35%, var(--border))" : "color-mix(in srgb, var(--warn) 40%, var(--border))",
        background: ok ? "var(--success-soft)" : "var(--warn-soft)",
      }}
    >
      <div className="card-body">
        <div className="row-between wrap">
          <div className="row">
            {ok ? (
              <CheckCircle2 size={18} style={{ color: "var(--success)" }} />
            ) : (
              <AlertTriangle size={18} style={{ color: "var(--warn)" }} />
            )}
            <span className="strong">{summary.message || "Import finished"}</span>
          </div>
          <Link to={targetHref} className="btn btn-sm btn-outline" style={{ textDecoration: "none" }}>
            View imported {isWhatsApp ? "conversations" : "records"}
          </Link>
        </div>
        <div className="stat-strip mt-4" style={{ background: "var(--surface)" }}>
          <div><div className="label">Rows read</div><div className="value">{summary.total_rows}</div></div>
          <div><div className="label">Created</div><div className="value">{summary.created_rows}</div></div>
          <div><div className="label">Updated</div><div className="value">{summary.updated_rows}</div></div>
          <div><div className="label">Skipped</div><div className="value">{summary.skipped_rows}</div></div>
          <div><div className="label">Errors</div><div className="value">{summary.error_rows}</div></div>
        </div>
        {summary.errors.length > 0 ? (
          <div className="mt-4">
            <div className="label" style={{ marginBottom: 6 }}>Rows that need attention</div>
            <div style={{ maxHeight: 180, overflow: "auto" }}>
              <table className="data" style={{ fontSize: 12 }}>
                <thead>
                  <tr>
                    <th className="num">Row</th>
                    <th>Issue</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.errors.slice(0, 20).map((error, index) => (
                    <tr key={index}>
                      <td className="num">{String((error as Record<string, unknown>).row ?? index + 1)}</td>
                      <td className="small">{String((error as Record<string, unknown>).error ?? JSON.stringify(error))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

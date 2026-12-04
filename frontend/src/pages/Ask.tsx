/** Ask your data — plain-English questions over the property database (read + guarded write). */
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCheck,
  ClipboardCopy,
  Database,
  Download,
  History,
  Play,
  RefreshCw,
  Save,
  Send,
  ShieldAlert,
  Sparkles,
  Table2,
  Trash2,
} from "lucide-react";
import { api } from "../lib/api";
import type {
  AskResponse,
  SavedQuery,
  SchemaCatalog,
  SqlQueryLog,
  WriteApplyResult,
  WritePlanPreview,
} from "../lib/types";
import { formatDateTime, relativeTime, statusLabel } from "../lib/format";
import { useAsync, useCopyToClipboard } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ErrorState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  Tabs,
  Textarea,
  useToast,
} from "../components/ui";
import { ConfirmModal, SqlBlock } from "../components/ui-intel/shared";
import { AskResultChart } from "../components/ui-intel/charts";
import {
  askColumnNames,
  csvFilename,
  detectAskChart,
  downloadCsv,
  errorMessage,
  formatAskValue,
} from "../components/ui-intel/utils";
import "../components/ui-intel/intel.css";

const FALLBACK_EXAMPLES: { question: string; label?: string }[] = [
  { question: "How many active listings in Kothrud?" },
  { question: "Average price per sqft by locality for sale listings" },
  { question: "Which buyers have budget above 1.5 crore?" },
  { question: "Show me the 10 newest listings" },
  { question: "How many calls this week?" },
];

function logTone(status: string | null | undefined): string {
  if (!status) return "muted";
  if (["ok", "success", "completed", "succeeded"].includes(status)) return "green";
  if (["error", "failed", "blocked"].includes(status)) return "red";
  return "muted";
}

function valueText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value);
}

/** Dynamic result table with heuristic value formatting. */
function ResultsTable({ columns, rows }: { columns: string[]; rows: Record<string, unknown>[] }) {
  if (columns.length === 0) {
    return <div className="intel-note">The query returned no columns.</div>;
  }
  if (rows.length === 0) {
    return <div className="intel-note">The query ran successfully but returned no rows.</div>;
  }
  return (
    <div className="intel-table-scroll">
      <table className="data intel-result-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column}>{column.replace(/_/g, " ")}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => (
                <td key={column} title={valueText(row[column])} className="num">
                  {formatAskValue(column, row[column])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function resultColumns(rows: Record<string, unknown>[]): string[] {
  const columns: string[] = [];
  for (const row of rows.slice(0, 20)) {
    for (const key of Object.keys(row)) {
      if (!columns.includes(key)) columns.push(key);
    }
  }
  return columns;
}

export default function AskPage() {
  const toast = useToast();
  const [copied, copy] = useCopyToClipboard();

  const healthState = useAsync(() => api.health().catch(() => null), []);
  const examplesState = useAsync(() => api.ask.examples().catch(() => FALLBACK_EXAMPLES), []);
  const historyState = useAsync(() => api.ask.history({ page: 1, page_size: 14 }), []);
  const savedState = useAsync(() => api.ask.saved(), []);

  const [mode, setMode] = useState<"read" | "write">("read");
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [answerView, setAnswerView] = useState<"table" | "chart">("table");

  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState<WritePlanPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [applyResult, setApplyResult] = useState<WriteApplyResult | null>(null);

  const [schemaOpen, setSchemaOpen] = useState(false);
  const schemaState = useAsync<SchemaCatalog | null>(
    () => (schemaOpen ? api.ask.schema() : Promise.resolve(null)),
    [schemaOpen],
  );

  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saving, setSaving] = useState(false);
  const [deletingSaved, setDeletingSaved] = useState<SavedQuery | null>(null);
  const [deleting, setDeleting] = useState(false);

  const examples = examplesState.data && examplesState.data.length > 0 ? examplesState.data : FALLBACK_EXAMPLES;
  const aiMode = healthState.data?.ai_mode || "";
  const isHeuristic = Boolean(healthState.data) && (aiMode === "heuristic" || aiMode === "disabled");
  const historyItems: SqlQueryLog[] = historyState.data?.items ?? [];
  const savedQueries: SavedQuery[] = savedState.data ?? [];
  const columns = answer ? askColumnNames(answer) : [];
  const chartSpec = useMemo(() => (answer ? detectAskChart(answer) : null), [answer]);

  const bigNumber = useMemo(() => {
    if (!answer || answer.rows.length !== 1) return null;
    const singleColumns = askColumnNames(answer);
    if (singleColumns.length !== 1) return null;
    const key = singleColumns[0];
    const value = answer.rows[0]?.[key];
    if (typeof value === "number" || (typeof value === "string" && value.trim() !== "" && !Number.isNaN(Number(value)))) {
      return { key, text: formatAskValue(key, value) };
    }
    return null;
  }, [answer]);

  const runAsk = async (text: string) => {
    if (!text.trim() || asking) return;
    setAsking(true);
    setAskError(null);
    try {
      const response = await api.ask.ask(text.trim());
      setAnswer(response);
      const spec = detectAskChart(response);
      setAnswerView(
        response.chart_hint === "table" || response.chart_hint === "number" || spec === null ? "table" : "chart",
      );
      historyState.reload();
    } catch (error) {
      setAskError(errorMessage(error));
    } finally {
      setAsking(false);
    }
  };

  const runPreview = async (text: string) => {
    if (!text.trim() || previewLoading) return;
    setPreviewLoading(true);
    setPreviewError(null);
    setPreview(null);
    setApplyResult(null);
    try {
      const response = await api.ask.writePreview(text.trim());
      setPreview(response);
    } catch (error) {
      setPreviewError(errorMessage(error));
    } finally {
      setPreviewLoading(false);
    }
  };

  const submit = () => {
    const text = question.trim();
    if (!text) return;
    if (mode === "write") {
      void runPreview(text);
    } else {
      void runAsk(text);
    }
  };

  const useExample = (text: string) => {
    setQuestion(text);
    if (mode !== "read") setMode("read");
    void runAsk(text);
  };

  const reAsk = (text: string) => {
    setMode("read");
    setQuestion(text);
    void runAsk(text);
  };

  const changeMode = (value: "read" | "write") => {
    setMode(value);
    setApplyResult(null);
    if (value === "read") {
      setPreview(null);
      setPreviewError(null);
    }
  };

  const confirmWrite = async () => {
    if (!preview || applying) return;
    setApplying(true);
    try {
      const result = await api.ask.writeConfirm(preview.preview_id);
      setApplyResult(result);
      setPreview(null);
      toast.success(`Applied ${result.applied} change${result.applied === 1 ? "" : "s"}.`);
      historyState.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setApplying(false);
    }
  };

  const startSave = () => {
    if (!answer) return;
    setSaveName(answer.question.slice(0, 80));
    setSaveOpen(true);
  };

  const confirmSave = async () => {
    if (!answer || saving) return;
    const name = saveName.trim();
    if (!name) {
      toast.error("Give the saved query a name.");
      return;
    }
    setSaving(true);
    try {
      await api.ask.save({
        name,
        question: answer.question,
        sql_text: answer.sql,
        chart: answer.chart_hint || undefined,
      });
      toast.success("Query saved.");
      setSaveOpen(false);
      savedState.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const confirmDeleteSaved = async () => {
    if (!deletingSaved || deleting) return;
    setDeleting(true);
    try {
      await api.ask.removeSaved(deletingSaved.id);
      toast.success("Saved query deleted.");
      setDeletingSaved(null);
      savedState.reload();
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setDeleting(false);
    }
  };

  const downloadResults = () => {
    if (!answer || columns.length === 0) return;
    downloadCsv(csvFilename(answer.question), columns, answer.rows);
    toast.info("CSV download started.");
  };

  const historyStatus = (item: SqlQueryLog) => (
    <Badge tone={logTone(item.status)}>{statusLabel(item.status)}</Badge>
  );

  return (
    <div className="page">
      <PageHeader
        title="Ask your data"
        subtitle="Plain-English questions answered from your listings, buyers, calls and matches — guarded, audited SQL."
        actions={
          <>
            <Button variant="outline" icon={<History size={14} />} onClick={historyState.reload} loading={historyState.loading}>
              Refresh history
            </Button>
            <Link to="/settings" className="btn btn-outline" style={{ textDecoration: "none" }}>
              <Database size={14} /> AI settings
            </Link>
          </>
        }
      />

      <section className="intel-hero" aria-labelledby="ask-hero-title">
        <div className="intel-hero-top">
          <div style={{ minWidth: 0 }}>
            <h2 className="intel-hero-title" id="ask-hero-title">
              Ask your property data in plain English
            </h2>
            <div className="intel-hero-sub">
              Read mode runs one validated <span className="mono">SELECT</span> against a read-only connection. Write
              mode first shows a validated, parameterised plan — nothing changes until you confirm.
            </div>
          </div>
          <div className="intel-hero-mode">
            <Tabs
              items={[
                { value: "read", label: "Read (safe)" },
                { value: "write", label: "Change data" },
              ]}
              value={mode}
              onChange={(value) => changeMode(value as "read" | "write")}
            />
          </div>
        </div>
        <div className="intel-hero-body">
          <div className="intel-example-chips" aria-label="Example questions">
            {examples.slice(0, 6).map((example) => (
              <button
                key={example.question}
                type="button"
                className="intel-example-chip"
                onClick={() => useExample(example.question)}
                title={example.question}
              >
                {example.label || example.question}
              </button>
            ))}
          </div>
          <Textarea
            className="intel-ask-input"
            aria-label={mode === "read" ? "Your question about the property data" : "Describe the data change"}
            placeholder={
              mode === "read"
                ? "e.g. Average price per sqft by locality for sale listings in Kothrud"
                : "e.g. Mark property MPK-P-00042 as sold and set status to sold"
            }
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
                event.preventDefault();
                submit();
              }
            }}
          />
          <div className="intel-ask-actions">
            <Button
              variant={mode === "write" ? "danger" : "primary"}
              size="lg"
              icon={mode === "write" ? <ShieldAlert size={15} /> : <Send size={15} />}
              loading={asking || previewLoading}
              disabled={!question.trim()}
              onClick={submit}
            >
              {mode === "write" ? "Preview changes" : "Ask"}
            </Button>
            {question ? (
              <Button variant="ghost" size="sm" onClick={() => setQuestion("")} disabled={asking || previewLoading}>
                Clear
              </Button>
            ) : null}
            {healthState.data ? (
              <Badge tone={isHeuristic ? "muted" : "brand"} dot>
                {isHeuristic ? "Rules-based answers" : `AI: ${aiMode || "configured"}`}
              </Badge>
            ) : null}
            <span className="intel-kbd-hint">
              <span className="intel-kbd">Ctrl</span> + <span className="intel-kbd">Enter</span> to ask
            </span>
          </div>
          {mode === "write" ? (
            <div className="intel-note warn">
              <ShieldAlert size={15} style={{ flex: "none", marginTop: 1 }} />
              <div>
                Change mode previews a plan first. Writes are validated and parameterised; nothing is written until you
                press <strong>Confirm &amp; apply</strong>.
              </div>
            </div>
          ) : null}
          {isHeuristic ? (
            <div className="intel-note">
              <AlertTriangle size={15} style={{ flex: "none", marginTop: 1 }} />
              <div>
                Rules-based mode — connect DeepSeek in <Link to="/settings">Settings</Link> for richer questions and
                better SQL.
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <div className="intel-split-ask">
        <div className="intel-answer">
          {/* ---------------------------------------------------------- write */}
          {mode === "write" ? (
            previewError ? (
              <Card>
                <ErrorState message={previewError} onRetry={() => void runPreview(question)} />
              </Card>
            ) : previewLoading ? (
              <Card>
                <LoadingBlock label="Validating your change and building a plan…" rows={4} />
              </Card>
            ) : applyResult ? (
              <Card className="card-pad">
                <div className="row gap-2 wrap">
                  <CheckCheck size={20} color="var(--success)" style={{ flex: "none" }} />
                  <h3>Changes applied</h3>
                  <Badge tone="green">{applyResult.applied} changed</Badge>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="ml-auto"
                    onClick={() => {
                      setApplyResult(null);
                      setQuestion("");
                    }}
                  >
                    Ask another
                  </Button>
                </div>
                <p className="small muted mt-2">{applyResult.message}</p>
                {applyResult.results.length > 0 ? (
                  <div className="mt-4">
                    <div className="intel-match-label">Affected records</div>
                    <ResultsTable columns={resultColumns(applyResult.results)} rows={applyResult.results} />
                  </div>
                ) : null}
              </Card>
            ) : preview ? (
              <Card>
                <CardHeader
                  title="Review the plan"
                  sub={preview.question}
                  actions={
                    <Badge tone="amber">
                      {preview.plan.length} operation{preview.plan.length === 1 ? "" : "s"}
                    </Badge>
                  }
                />
                <div className="card-body">
                  <p className="small" style={{ color: "var(--ink-2)" }}>
                    {preview.summary}
                  </p>
                  {preview.warnings.length > 0 ? (
                    <div className="intel-warning-list mt-2">
                      {preview.warnings.map((warning) => (
                        <div key={warning} className="intel-warning-item">
                          <AlertTriangle size={13} style={{ flex: "none", marginTop: 1 }} />
                          <span>{warning}</span>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  <div className="mt-4">
                    <div className="intel-match-label">Planned operations</div>
                    {preview.plan.length === 0 ? (
                      <div className="intel-note">No operations were generated from this request.</div>
                    ) : (
                      <div className="intel-table-scroll">
                        <table className="data">
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Operation</th>
                              <th>Entity</th>
                              <th>Record</th>
                              <th>Fields</th>
                            </tr>
                          </thead>
                          <tbody>
                            {preview.plan.map((operation, index) => (
                              <tr key={`${operation.entity}-${operation.id ?? index}-${index}`}>
                                <td className="num">{index + 1}</td>
                                <td>
                                  <Badge
                                    tone={
                                      operation.op === "delete" ? "red" : operation.op === "update" ? "amber" : "green"
                                    }
                                  >
                                    {operation.op}
                                  </Badge>
                                </td>
                                <td className="small" style={{ fontWeight: 600 }}>
                                  {operation.entity}
                                </td>
                                <td className="num">{operation.id ?? "new"}</td>
                                <td className="small" style={{ maxWidth: 380 }}>
                                  {Object.entries(operation.values)
                                    .map(([key, value]) => `${key.replace(/_/g, " ")}: ${valueText(value)}`)
                                    .join(" · ") || "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  {preview.preview_rows.length > 0 ? (
                    <div className="mt-4">
                      <div className="intel-match-label">Records affected</div>
                      <ResultsTable
                        columns={resultColumns(preview.preview_rows)}
                        rows={preview.preview_rows}
                      />
                    </div>
                  ) : null}

                  <div className="intel-write-banner mt-4">
                    <div className="row gap-2">
                      <ShieldAlert size={17} style={{ color: "var(--danger)", flex: "none" }} />
                      <h4>Review carefully — this will modify your database</h4>
                    </div>
                    <p>
                      Nothing has been written yet. The plan above is validated and parameterised; confirming applies
                      exactly these {preview.plan.length} operation{preview.plan.length === 1 ? "" : "s"} and records an
                      audit entry.
                    </p>
                    {preview.expires_at ? (
                      <p className="xs muted">Preview expires {formatDateTime(preview.expires_at)}.</p>
                    ) : null}
                    <div className="row gap-2 wrap">
                      <Button
                        variant="danger"
                        icon={<CheckCheck size={14} />}
                        loading={applying}
                        onClick={() => void confirmWrite()}
                      >
                        Confirm &amp; apply
                      </Button>
                      <Button
                        variant="ghost"
                        onClick={() => {
                          setPreview(null);
                          setPreviewError(null);
                        }}
                        disabled={applying}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                </div>
              </Card>
            ) : (
              <Card className="card-pad">
                <div className="row gap-2" style={{ marginBottom: 8 }}>
                  <ShieldAlert size={20} color="var(--warn)" style={{ flex: "none" }} />
                  <h3>Change data safely</h3>
                </div>
                <p className="small muted">
                  Describe the change in plain English — for example correcting a listing price, changing a status or
                  linking a buyer. Write mode always produces a preview plan first. Operations are validated,
                  parameterised and audited; nothing changes before you confirm.
                </p>
                <ul className="small muted" style={{ margin: "10px 0 0", paddingLeft: 18, lineHeight: 1.8 }}>
                  <li>Only properties, requirements and contacts can be changed.</li>
                  <li>Each plan shows the exact operations and affected records.</li>
                  <li>Cancel any time — no partial writes happen before confirmation.</li>
                </ul>
                <div className="mt-4">
                  <div className="intel-match-label">Try a change request</div>
                  <div className="intel-example-chips">
                    <button
                      type="button"
                      className="intel-example-chip"
                      onClick={() => setQuestion("Set the status of property MPK-P-00042 to sold")}
                    >
                      Mark a listing as sold
                    </button>
                    <button
                      type="button"
                      className="intel-example-chip"
                      onClick={() => setQuestion("Update the budget of requirement 12 to 1.5 crore")}
                    >
                      Update a buyer budget
                    </button>
                  </div>
                </div>
              </Card>
            )
          ) : askError ? (
            /* ----------------------------------------------------------- read */
            <Card>
              <ErrorState message={askError} onRetry={() => void runAsk(question)} />
            </Card>
          ) : asking ? (
            <Card>
              <LoadingBlock label="Understanding your question and running SQL…" rows={4} />
            </Card>
          ) : answer ? (
            <Card>
              <div className="card-body">
                <div className="intel-answer-head">
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="intel-answer-question">{answer.question}</div>
                    <div className="intel-answer-explain">
                      {answer.explanation ||
                        (answer.blocked_reason
                          ? "This question could not be answered safely."
                          : `Returned ${answer.row_count.toLocaleString("en-IN")} row${answer.row_count === 1 ? "" : "s"} across ${columns.length} column${columns.length === 1 ? "" : "s"}.`)}
                    </div>
                  </div>
                  {answer.blocked_reason ? (
                    <Badge tone="red">Blocked</Badge>
                  ) : (
                    <Badge tone="green" dot>
                      Answered
                    </Badge>
                  )}
                </div>

                <div className="intel-meta mt-2">
                  <Badge tone={answer.provider && answer.provider !== "heuristic" ? "brand" : "muted"}>
                    {answer.provider || "heuristic"}
                  </Badge>
                  <span className="xs muted">{answer.duration_ms.toLocaleString("en-IN")} ms</span>
                  <span className="intel-meta-sep" />
                  <span className="xs muted">
                    {answer.row_count.toLocaleString("en-IN")} row{answer.row_count === 1 ? "" : "s"}
                  </span>
                  {answer.truncated ? (
                    <>
                      <span className="intel-meta-sep" />
                      <Badge tone="amber">Truncated</Badge>
                    </>
                  ) : null}
                  {answer.log_id !== null ? (
                    <>
                      <span className="intel-meta-sep" />
                      <span className="xs muted">log #{answer.log_id}</span>
                    </>
                  ) : null}
                </div>

                {answer.blocked_reason ? (
                  <div className="intel-note danger mt-2">
                    <ShieldAlert size={15} style={{ flex: "none", marginTop: 1 }} />
                    <div>
                      <strong>Query blocked.</strong> {answer.blocked_reason}
                    </div>
                  </div>
                ) : null}

                {bigNumber ? (
                  <div className="intel-number-card mt-4">
                    <div className="intel-number-label">{bigNumber.key.replace(/_/g, " ")}</div>
                    <div className="answer-number">{bigNumber.text}</div>
                  </div>
                ) : null}

                {answer.warnings.length > 0 ? (
                  <div className="intel-warning-list mt-4">
                    {answer.warnings.map((warning) => (
                      <div key={warning} className="intel-warning-item">
                        <AlertTriangle size={13} style={{ flex: "none", marginTop: 1 }} />
                        <span>{warning}</span>
                      </div>
                    ))}
                  </div>
                ) : null}

                {answer.sql ? (
                  <div className="mt-4">
                    <div className="intel-subsection-head">
                      <span className="intel-subsection-title">Generated SQL</span>
                      <div className="intel-subsection-actions">
                        <Button
                          size="sm"
                          variant="outline"
                          icon={copied ? <CheckCheck size={13} /> : <ClipboardCopy size={13} />}
                          onClick={() => copy(answer.sql)}
                        >
                          {copied ? "Copied" : "Copy SQL"}
                        </Button>
                      </div>
                    </div>
                    <div className="intel-sql-wrap">
                      <SqlBlock sql={answer.sql} />
                    </div>
                  </div>
                ) : null}

                {!answer.blocked_reason ? (
                  <div className="mt-4">
                    <div className="intel-subsection-head">
                      <span className="intel-subsection-title">Results</span>
                      <div className="intel-subsection-actions">
                        {chartSpec && answer.rows.length > 1 ? (
                          <Tabs
                            items={[
                              { value: "table", label: "Table" },
                              { value: "chart", label: "Chart" },
                            ]}
                            value={answerView}
                            onChange={(value) => setAnswerView(value as "table" | "chart")}
                          />
                        ) : null}
                        <Button
                          size="sm"
                          variant="outline"
                          icon={<Download size={13} />}
                          onClick={downloadResults}
                          disabled={columns.length === 0 || answer.rows.length === 0}
                        >
                          CSV
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          icon={<Save size={13} />}
                          onClick={startSave}
                          disabled={!answer.sql}
                        >
                          Save
                        </Button>
                      </div>
                    </div>
                    {answerView === "chart" && chartSpec ? (
                      <AskResultChart rows={answer.rows} spec={chartSpec} />
                    ) : (
                      <ResultsTable columns={columns} rows={answer.rows} />
                    )}
                    <div className="row-between mt-2">
                      <span className="xs muted">
                        {answer.row_count.toLocaleString("en-IN")} row{answer.row_count === 1 ? "" : "s"}
                        {answer.truncated ? " · result truncated to the row limit" : ""}
                      </span>
                      <span className="xs muted">All read queries are logged and audited.</span>
                    </div>
                  </div>
                ) : null}
              </div>
            </Card>
          ) : (
            <Card className="card-pad">
              <div className="row gap-2" style={{ marginBottom: 8 }}>
                <Sparkles size={20} color="var(--brand)" style={{ flex: "none" }} />
                <h3>Ask your first question</h3>
              </div>
              <p className="small muted">
                Ask about listings, buyers, budgets, calls or matches. Read mode turns your question into a single
                validated <span className="mono">SELECT</span> against a read-only database connection — safe to explore.
              </p>
              <div className="mt-4">
                <div className="intel-match-label">Try one of these</div>
                <div className="intel-example-chips">
                  {examples.slice(0, 5).map((example) => (
                    <button
                      key={example.question}
                      type="button"
                      className="intel-example-chip"
                      onClick={() => useExample(example.question)}
                    >
                      {example.label || example.question}
                    </button>
                  ))}
                </div>
              </div>
              {isHeuristic ? (
                <div className="intel-note mt-4">
                  <AlertTriangle size={15} style={{ flex: "none", marginTop: 1 }} />
                  <div>
                    Rules-based mode — connect DeepSeek in <Link to="/settings">Settings</Link> for richer questions.
                  </div>
                </div>
              ) : null}
              <div className="small muted mt-4">
                Only <span className="mono">SELECT</span> queries are allowed here. To change data, switch to{" "}
                <button type="button" className="intel-link-btn" onClick={() => changeMode("write")}>
                  Change data
                </button>{" "}
                mode.
              </div>
            </Card>
          )}

          {/* ------------------------------------------------------- schema */}
          <Card>
            <CardHeader
              title="Schema browser"
              sub="Tables and columns the read-only query engine can use."
              actions={
                <Button
                  size="sm"
                  variant="outline"
                  icon={<BookOpen size={13} />}
                  onClick={() => setSchemaOpen((open) => !open)}
                >
                  {schemaOpen ? "Hide schema" : "Browse schema"}
                </Button>
              }
            />
            {schemaOpen ? (
              schemaState.loading ? (
                <LoadingBlock label="Loading schema catalogue…" />
              ) : schemaState.error ? (
                <ErrorState message={schemaState.error} onRetry={schemaState.reload} />
              ) : schemaState.data ? (
                <div className="card-body">
                  <div className="intel-note">
                    Read mode only allows <span className="mono">SELECT</span> statements on allow-listed tables, with a
                    forced row limit and an 8-second statement timeout.
                  </div>
                  <div className="intel-schema-list mt-4">
                    {schemaState.data.tables.map((table) => (
                      <details key={table.name} className="intel-schema-table-item">
                        <summary>
                          <Database size={13} />
                          <span className="mono">{table.name}</span>
                          <span className="xs muted truncate" style={{ flex: 1 }}>
                            {table.description || ""}
                          </span>
                          <Badge tone="muted">{table.columns.length} cols</Badge>
                        </summary>
                        <div className="intel-schema-body">
                          <div className="intel-schema-cols">
                            {table.columns.map((column) => (
                              <div key={column.name} className="intel-schema-col">
                                <span className="intel-schema-colname">{column.name}</span>
                                <span className="intel-schema-coltype">{column.type}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      </details>
                    ))}
                  </div>
                  {schemaState.data.examples.length > 0 ? (
                    <div className="mt-4">
                      <div className="intel-match-label">Example question → SQL</div>
                      {schemaState.data.examples.slice(0, 6).map((example) => (
                        <div key={example.question} className="intel-example-sql">
                          <div className="strong">{example.question}</div>
                          <span className="mono">{example.sql}</span>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null
            ) : null}
          </Card>
        </div>

        {/* -------------------------------------------------------- sidebar */}
        <div className="intel-sticky">
          <Card>
            <CardHeader
              title="Recent questions"
              sub="Click a question to ask it again"
              actions={
                <Button
                  size="sm"
                  variant="ghost"
                  iconOnly
                  icon={<RefreshCw size={13} />}
                  aria-label="Refresh history"
                  onClick={historyState.reload}
                  loading={historyState.loading}
                />
              }
            />
            <div className="card-body" style={{ paddingTop: 8 }}>
              {historyState.error ? (
                <div className="intel-history-empty">
                  History unavailable: {historyState.error}
                  <div className="mt-2">
                    <Button size="sm" variant="outline" onClick={historyState.reload}>
                      Try again
                    </Button>
                  </div>
                </div>
              ) : historyState.loading && historyItems.length === 0 ? (
                <LoadingBlock label="Loading history…" rows={3} />
              ) : historyItems.length === 0 ? (
                <div className="intel-history-empty">No questions yet. Your queries will be listed here.</div>
              ) : (
                <div className="intel-history-list">
                  {historyItems.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="intel-history-item"
                      onClick={() => reAsk(item.question)}
                      title={item.error || "Ask this question again"}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="intel-history-q">{item.question}</div>
                        <div className="intel-history-meta">
                          {historyStatus(item)}
                          <span>{item.mode}</span>
                          <span>·</span>
                          <span>{relativeTime(item.created_at)}</span>
                          {item.row_count !== null ? (
                            <>
                              <span>·</span>
                              <span>{item.row_count} rows</span>
                            </>
                          ) : null}
                        </div>
                      </div>
                      <ArrowUpRight size={13} className="muted" style={{ flex: "none", marginTop: 2 }} />
                    </button>
                  ))}
                </div>
              )}
            </div>
          </Card>

          <Card>
            <CardHeader
              title="Saved queries"
              sub="Reusable questions you keep at hand"
              actions={
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Save size={13} />}
                  onClick={startSave}
                  disabled={!answer || !answer.sql}
                >
                  Save current
                </Button>
              }
            />
            <div className="card-body" style={{ paddingTop: 8 }}>
              {savedState.error ? (
                <div className="intel-history-empty">
                  Saved queries unavailable: {savedState.error}
                  <div className="mt-2">
                    <Button size="sm" variant="outline" onClick={savedState.reload}>
                      Try again
                    </Button>
                  </div>
                </div>
              ) : savedState.loading && savedQueries.length === 0 ? (
                <LoadingBlock label="Loading saved queries…" rows={2} />
              ) : savedQueries.length === 0 ? (
                <div className="intel-history-empty">
                  No saved queries yet. Ask a question, then use <strong>Save</strong> to keep it here.
                </div>
              ) : (
                <div>
                  {savedQueries.map((query) => (
                    <div key={query.id} className="intel-saved-row">
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="intel-saved-name truncate">{query.name}</div>
                        <div className="xs muted truncate">{query.question || query.sql_text.slice(0, 80)}</div>
                        <div className="xs muted">{relativeTime(query.created_at)}</div>
                      </div>
                      <div className="row" style={{ gap: 2, flex: "none" }}>
                        <Button
                          size="sm"
                          variant="ghost"
                          iconOnly
                          icon={<Play size={13} />}
                          aria-label={`Ask saved query ${query.name}`}
                          disabled={!query.question}
                          onClick={() => query.question && reAsk(query.question)}
                        />
                        <Button
                          size="sm"
                          variant="ghost"
                          iconOnly
                          icon={<Trash2 size={13} />}
                          aria-label={`Delete saved query ${query.name}`}
                          onClick={() => setDeletingSaved(query)}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>

          <Card className="card-pad">
            <div className="row gap-2">
              <Table2 size={15} className="muted" />
              <span className="small strong">How it works</span>
            </div>
            <ul className="small muted" style={{ margin: "8px 0 0", paddingLeft: 18, lineHeight: 1.75 }}>
              <li>Questions become one read-only SELECT with a forced limit.</li>
              <li>Only allow-listed tables and columns are reachable.</li>
              <li>Every query is logged with its SQL, timing and row count.</li>
              <li>Writes always need a preview and an explicit confirmation.</li>
            </ul>
          </Card>
        </div>
      </div>

      {/* ---------------------------------------------------------- modals */}
      <Modal
        open={saveOpen}
        onClose={() => (saving ? undefined : setSaveOpen(false))}
        title="Save this query"
        sub="Saved queries can be re-run from the Ask sidebar."
        footer={
          <>
            <Button variant="ghost" onClick={() => setSaveOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button variant="primary" icon={<Save size={14} />} loading={saving} onClick={() => void confirmSave()}>
              Save query
            </Button>
          </>
        }
      >
        <div style={{ display: "grid", gap: 12 }}>
          <Field label="Name" htmlFor="saved-query-name" required>
            <Input
              id="saved-query-name"
              value={saveName}
              placeholder="e.g. Weekly price review"
              onChange={(event) => setSaveName(event.target.value)}
            />
          </Field>
          {answer ? (
            <div>
              <div className="intel-match-label">Question</div>
              <div className="small">{answer.question}</div>
              <div className="intel-match-label mt-4">SQL</div>
              <SqlBlock sql={answer.sql} />
            </div>
          ) : null}
        </div>
      </Modal>

      <ConfirmModal
        open={deletingSaved !== null}
        onClose={() => (deleting ? undefined : setDeletingSaved(null))}
        title="Delete saved query"
        sub={deletingSaved?.name}
        confirmLabel="Delete"
        confirmTone="danger"
        loading={deleting}
        onConfirm={() => void confirmDeleteSaved()}
      >
        <p className="small muted">
          This removes the saved query from your library. The question and its history remain in the query log.
        </p>
      </ConfirmModal>

      {historyState.data && historyState.data.total > historyItems.length ? (
        <div className="xs muted center mt-4">
          Showing the {historyItems.length} most recent of {historyState.data.total} logged queries.
        </div>
      ) : null}
    </div>
  );
}

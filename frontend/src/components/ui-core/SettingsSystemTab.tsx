/** Settings → System tab: runtime info, database counts, backup and docs. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Database, ExternalLink, HardDrive, RefreshCw, UploadCloud } from "lucide-react";
import { api } from "../../lib/api";
import { formatCompactNumber, titleCase } from "../../lib/format";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingBlock, useToast } from "../ui";
import { useAsync } from "../../lib/hooks";
import { errorMessage, formatBytes } from "./helpers";
import { InfoTile } from "./FormControls";
import { HelperCard } from "./SettingsControls";

export default function SettingsSystemTab() {
  const toast = useToast();
  const system = useAsync(() => api.settings.system(), []);
  const [backingUp, setBackingUp] = useState(false);
  const [backupPath, setBackupPath] = useState<{ ok: boolean; path: string | null; bytes: number | null; message: string } | null>(
    null,
  );
  const [backupError, setBackupError] = useState<string | null>(null);

  const runBackup = async () => {
    setBackingUp(true);
    setBackupError(null);
    try {
      const result = await api.settings.backup();
      setBackupPath(result);
      if (result.ok) toast.success(result.message || "Backup created");
      else toast.error(result.message || "Backup failed");
    } catch (error) {
      const message = errorMessage(error, "Could not create a backup");
      setBackupError(message);
      toast.error(message);
    } finally {
      setBackingUp(false);
    }
  };

  if (system.loading && !system.data) {
    return (
      <Card>
        <LoadingBlock label="Reading system information…" />
      </Card>
    );
  }

  if (!system.data) {
    return <ErrorState message={system.error ?? "System information is unavailable"} onRetry={system.reload} />;
  }

  const info = system.data;
  const tableEntries = Object.entries(info.tables).sort((a, b) => b[1] - a[1]);

  return (
    <div className="settings-grid">
      <div style={{ display: "grid", gap: 14, alignContent: "start" }}>
        <Card>
          <CardHeader
            title="System information"
            sub={`Everything runs locally on this machine · v${info.app_version}`}
            actions={
              <Button variant="ghost" size="sm" icon={<RefreshCw size={13} />} onClick={system.reload}>
                Refresh
              </Button>
            }
          />
          <div className="card-body">
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
                gap: 10,
              }}
            >
              <InfoTile label="App version" value={info.app_version} />
              <InfoTile label="Environment" value={titleCase(info.environment) || info.environment} />
              <InfoTile label="Database" value={(info.database_dialect || "—").toUpperCase()} />
              <InfoTile label="Python" value={info.python_version || "—"} mono />
              <InfoTile label="Disk free" value={formatBytes((info.disk_free_mb ?? 0) * 1024 * 1024)} />
              <InfoTile label="Database URL" value={info.database_url_masked || "—"} mono />
              <InfoTile label="Data directory" value={info.data_dir || "—"} mono />
              <InfoTile label="Media directory" value={info.media_dir || "—"} mono />
            </div>
          </div>
        </Card>

        <Card>
          <CardHeader
            title="Database tables"
            sub="Row counts — useful before a backup or a bulk import."
            actions={<Badge tone="brand">{tableEntries.length} tables</Badge>}
          />
          <div className="card-body">
            {tableEntries.length === 0 ? (
              <EmptyState
                icon={Database}
                title="No tables reported"
                description="The database may still be initialising. Refresh in a moment."
                action={
                  <Button variant="outline" size="sm" onClick={system.reload}>
                    Refresh
                  </Button>
                }
              />
            ) : (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
                  gap: 8,
                }}
              >
                {tableEntries.map(([table, count]) => (
                  <div
                    key={table}
                    className="row-between"
                    style={{
                      padding: "7px 10px",
                      border: "1px solid var(--border)",
                      borderRadius: "var(--radius-sm)",
                      background: "var(--surface-2)",
                    }}
                  >
                    <span className="small muted truncate" title={table}>
                      {titleCase(table)}
                    </span>
                    <span className="num small strong">{formatCompactNumber(count)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      </div>

      <div style={{ display: "grid", gap: 14, alignContent: "start", position: "sticky", top: 86 }}>
        <Card pad>
          <div className="row" style={{ gap: 9, marginBottom: 8 }}>
            <span className="integration-icon" style={{ width: 30, height: 30 }}>
              <HardDrive size={15} />
            </span>
            <h3 style={{ fontSize: 13.5 }}>Backup</h3>
          </div>
          <p className="small muted">
            Create a timestamped copy of the local database and media directory. Keep the copy on another drive.
          </p>
          <Button
            variant="primary"
            block
            className="mt-4"
            loading={backingUp}
            disabled={backingUp}
            onClick={() => void runBackup()}
            icon={<HardDrive size={14} />}
          >
            {backingUp ? "Creating backup…" : "Create backup now"}
          </Button>

          {backupError ? (
            <div className="small mt-2" style={{ color: "var(--danger)" }}>
              {backupError}
            </div>
          ) : null}

          {backupPath ? (
            <div className="mt-4" style={{ display: "grid", gap: 6 }}>
              <div className="row wrap" style={{ gap: 6 }}>
                <Badge tone={backupPath.ok ? "green" : "red"} dot>
                  {backupPath.ok ? "Backup ready" : "Backup failed"}
                </Badge>
                {backupPath.bytes ? <Badge tone="muted">{formatBytes(backupPath.bytes)}</Badge> : null}
              </div>
              <div className="small">{backupPath.message}</div>
              {backupPath.path ? (
                <div className="mono xs muted" style={{ overflowWrap: "anywhere" }}>
                  {backupPath.path}
                </div>
              ) : null}
            </div>
          ) : !backupError ? (
            <div className="hint mt-2">No backup created in this session yet.</div>
          ) : null}
        </Card>

        <Card pad>
          <div className="row" style={{ gap: 9, marginBottom: 8 }}>
            <span className="integration-icon" style={{ width: 30, height: 30 }}>
              <ExternalLink size={15} />
            </span>
            <h3 style={{ fontSize: 13.5 }}>Docs & data</h3>
          </div>
          <div style={{ display: "grid", gap: 8 }}>
            <a className="btn btn-outline btn-block" href="/api/docs" target="_blank" rel="noreferrer">
              <ExternalLink size={14} /> API docs (FastAPI)
            </a>
            <Link to="/imports" className="btn btn-outline btn-block">
              <UploadCloud size={14} /> Import existing data
            </Link>
            <Link to="/simulator" className="btn btn-outline btn-block">
              Open test console
            </Link>
          </div>
        </Card>

        <HelperCard title="Local-first, private by default" icon={Database}>
          Data lives in the local database file. API keys are encrypted at rest; nothing is uploaded unless you
          configure DeepSeek or ElevenLabs. Backups include the database and media folder.
        </HelperCard>
      </div>
    </div>
  );
}

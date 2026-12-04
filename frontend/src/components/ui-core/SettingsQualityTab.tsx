/** Settings → Data quality tab. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ClipboardList, ShieldCheck } from "lucide-react";
import { api } from "../../lib/api";
import type { QualityScanResult } from "../../lib/types";
import { Badge, Button, Card, CardHeader, ErrorState, FormSection, useToast } from "../ui";
import { asBool, asNumber, errorMessage } from "./helpers";
import { NumberField, SwitchRow } from "./FormControls";
import { HelperCard, SaveBar, type SettingsDraftProps } from "./SettingsControls";

export default function SettingsQualityTab(props: SettingsDraftProps) {
  const { values, setValue } = props;
  const toast = useToast();
  const [scan, setScan] = useState<QualityScanResult | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);

  const runScan = async () => {
    setScanning(true);
    setScanError(null);
    try {
      const result = await api.quality.scan();
      setScan(result);
      toast.success(result.message || "Quality scan finished");
    } catch (error) {
      const message = errorMessage(error, "The quality scan failed");
      setScanError(message);
      toast.error(message);
    } finally {
      setScanning(false);
    }
  };

  return (
    <div className="settings-grid">
      <Card>
        <CardHeader
          title="Data quality rules"
          sub="Thresholds used when cleaning incoming WhatsApp and call data."
        />
        <div className="card-body" style={{ display: "grid", gap: 22 }}>
          <FormSection
            title="Duplicate detection"
            description="Pairs are compared on locality/type, price, area, address and source contact."
          >
            <div className="form-grid">
              <NumberField
                label="Review threshold"
                value={asNumber(values.dedupe_review_threshold, 0.75)}
                onChange={(value) => setValue("dedupe_review_threshold", value)}
                min={0}
                max={1}
                hint="0–1 · at or above this similarity a pair is sent to the review queue."
              />
              <NumberField
                label="Auto-merge threshold"
                value={asNumber(values.dedupe_auto_merge_threshold, 0.92)}
                onChange={(value) => setValue("dedupe_auto_merge_threshold", value)}
                min={0}
                max={1}
                hint="0–1 · must be higher than the review threshold."
              />
              <div className="span-2">
                <SwitchRow
                  label="Auto-merge duplicates above the threshold"
                  hint="Off by default: safe merges happen only when you enable this and run a scan."
                  checked={asBool(values.auto_merge_duplicates, false)}
                  onChange={(checked) => setValue("auto_merge_duplicates", checked)}
                />
              </div>
            </div>
          </FormSection>

          <FormSection title="Matching & price sanity" description="How strict the desk is when pairing buyers with listings.">
            <div className="form-grid">
              <NumberField
                label="Minimum match score"
                value={asNumber(values.match_min_score, 55)}
                onChange={(value) => setValue("match_min_score", value)}
                min={0}
                max={100}
                hint="0–100 · only matches at or above this score are shown to you."
              />
              <NumberField
                label="Price sanity tolerance"
                value={asNumber(values.price_sanity_pct, 0.3)}
                onChange={(value) => setValue("price_sanity_pct", value)}
                min={0}
                max={1}
                hint="0–1 · e.g. 0.30 warns when price/sq ft deviates more than 30% from the locality benchmark."
              />
            </div>
          </FormSection>

          <FormSection title="Housekeeping" description="Keep the inventory tidy as time passes.">
            <div className="form-grid">
              <NumberField
                label="Archive stale listings after"
                value={asNumber(values.auto_archive_stale_days, 90)}
                onChange={(value) => setValue("auto_archive_stale_days", value)}
                min={0}
                max={3650}
                integer
                hint="Days since a listing was last seen. 0 disables automatic archiving."
              />
            </div>
          </FormSection>

          <SaveBar
            dirty={props.dirty}
            saving={props.saving}
            onSave={props.onSave}
            onDiscard={props.onDiscard}
            label="Save quality settings"
          />
        </div>
      </Card>

      <div style={{ display: "grid", gap: 14, alignContent: "start", position: "sticky", top: 86 }}>
        <Card pad>
          <div className="row-between" style={{ gap: 10, alignItems: "flex-start" }}>
            <div className="row" style={{ gap: 9 }}>
              <span className="integration-icon" style={{ width: 30, height: 30 }}>
                <ShieldCheck size={15} />
              </span>
              <div>
                <div className="small strong">Run a quality scan</div>
                <div className="hint">Duplicates, validation issues, review items and a fresh score.</div>
              </div>
            </div>
          </div>
          <Button
            variant="primary"
            block
            className="mt-4"
            loading={scanning}
            disabled={scanning}
            onClick={() => void runScan()}
            icon={<ClipboardList size={14} />}
          >
            {scanning ? "Scanning…" : "Run quality scan"}
          </Button>

          {scanError ? (
            <div className="mt-4">
              <ErrorState message={scanError} onRetry={() => void runScan()} />
            </div>
          ) : null}

          {scan ? (
            <div className="mt-4" style={{ display: "grid", gap: 10 }}>
              <div className="row wrap" style={{ gap: 6 }}>
                <Badge tone={scan.score >= 80 ? "green" : scan.score >= 60 ? "amber" : "red"} dot>
                  Score {Math.round(scan.score)}
                </Badge>
                <Badge tone="muted">{scan.duration_ms} ms</Badge>
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 1,
                  background: "var(--border)",
                  border: "1px solid var(--border)",
                  borderRadius: "var(--radius-sm)",
                  overflow: "hidden",
                }}
              >
                <ScanStat label="Duplicate pairs" value={scan.duplicates_found} />
                <ScanStat label="Auto-merged" value={scan.auto_merged} />
                <ScanStat label="Integrity issues" value={scan.integrity_issues} />
                <ScanStat label="Review items" value={scan.review_items_created} />
              </div>
              <div className="small muted">{scan.message}</div>
              <Link to="/quality" className="small">
                Open the review queue →
              </Link>
            </div>
          ) : !scanError ? (
            <div className="row mt-4" style={{ gap: 8, alignItems: "flex-start" }}>
              <CheckCircle2 size={15} style={{ color: "var(--muted)", flex: "none", marginTop: 2 }} />
              <span className="xs muted">
                A scan does not change listings unless auto-merge is requested. It refreshes the dashboard quality
                score and adds uncertain items to the review queue.
              </span>
            </div>
          ) : null}
        </Card>

        <HelperCard title="How thresholds work" icon={AlertTriangle}>
          <p>
            Similarity is scored 0–1. A pair above the <strong>review threshold</strong> becomes a review item; above the
            higher <strong>auto-merge threshold</strong> it can be merged automatically if you enable that switch.
          </p>
          <p style={{ marginTop: 6 }}>
            Price sanity compares each listing's price per sq ft with the locality band. Outliers are flagged, never
            deleted.
          </p>
          <p style={{ marginTop: 6 }} className="xs">
            All merges and edits are audited so you can see what changed.
          </p>
        </HelperCard>
      </div>
    </div>
  );
}

function ScanStat({ label, value }: { label: string; value: number }) {
  return (
    <div style={{ background: "var(--surface)", padding: "9px 11px" }}>
      <div className="xs muted">{label}</div>
      <div className="num strong" style={{ fontSize: 17 }}>
        {value}
      </div>
    </div>
  );
}

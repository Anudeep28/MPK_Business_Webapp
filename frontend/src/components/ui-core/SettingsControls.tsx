/** Shared Settings building blocks: secret inputs, save bar, integration status, tests. */
import { useCallback, useId, useState, type ReactNode } from "react";
import { Check, Copy, type LucideIcon } from "lucide-react";
import { api } from "../../lib/api";
import type { IntegrationStatus, ProviderTestResult, SecretStatus } from "../../lib/types";
import { titleCase, truncate } from "../../lib/format";
import { useCopyToClipboard } from "../../lib/hooks";
import { Badge, Button, Card, Field, Input } from "../ui";
import { errorMessage } from "./helpers";

/* ------------------------------------------------------------------ props */

/** Props every settings form tab receives from `pages/Settings.tsx`. */
export type SettingsDraftProps = {
  values: Record<string, unknown>;
  loaded: Record<string, unknown>;
  setValue: (key: string, value: unknown) => void;
  secrets: Record<string, SecretStatus>;
  secretDraft: Record<string, string>;
  setSecret: (key: string, value: string) => void;
  onClearSecret: (key: string, label: string) => void;
  integrations: Record<string, IntegrationStatus>;
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  onDiscard: () => void;
};

/* --------------------------------------------------------------- secrets */

export function SecretField({
  label,
  hint,
  status,
  value,
  onChange,
  onClear,
  disabled = false,
}: {
  label: string;
  hint?: string;
  status?: SecretStatus;
  value: string;
  onChange: (value: string) => void;
  onClear?: () => void;
  disabled?: boolean;
}) {
  const id = useId();
  const configured = Boolean(status?.is_set);
  const fromEnvironment = status?.source === "environment";
  const sourceLabel = fromEnvironment
    ? "Set by environment variable"
    : status?.source === "database"
      ? "Saved in this app"
      : "Not configured";

  return (
    <Field label={label} hint={hint} htmlFor={id}>
      <div className="row wrap" style={{ gap: 6, marginBottom: 6 }}>
        <Badge tone={configured ? "green" : "muted"} dot>
          {configured ? "Configured" : "Not configured"}
        </Badge>
        {configured && status?.masked ? <span className="mono muted">{status.masked}</span> : null}
        {configured && status?.hint ? <span className="xs muted">{status.hint}</span> : null}
        <span className="xs muted" style={{ marginLeft: "auto" }}>
          {sourceLabel}
        </span>
      </div>
      <div className="row" style={{ gap: 6 }}>
        <Input
          id={id}
          type="password"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={
            fromEnvironment
              ? "Managed by an environment variable — edit it there"
              : configured
                ? "Enter a new value to replace…"
                : "Paste the key…"
          }
          autoComplete="new-password"
          disabled={disabled || fromEnvironment}
        />
        {configured && onClear && !fromEnvironment ? (
          <Button variant="danger" size="sm" onClick={onClear} disabled={disabled}>
            Clear
          </Button>
        ) : null}
      </div>
    </Field>
  );
}

/* ----------------------------------------------------------------- save */

export function SaveBar({
  dirty,
  saving,
  onSave,
  onDiscard,
  label = "Save changes",
  savedHint = "All changes saved",
  dirtyHint = "Unsaved changes",
}: {
  dirty: boolean;
  saving: boolean;
  onSave: () => void;
  onDiscard?: () => void;
  label?: string;
  savedHint?: string;
  dirtyHint?: string;
}) {
  return (
    <div className="row-between mt-4" style={{ paddingTop: 14, borderTop: "1px solid var(--border)" }}>
      <div className="row" style={{ gap: 7 }}>
        <span
          style={{
            width: 7,
            height: 7,
            borderRadius: 999,
            background: dirty ? "var(--accent)" : "var(--success)",
            flex: "none",
          }}
        />
        <span className="small muted">{dirty ? dirtyHint : savedHint}</span>
      </div>
      <div className="row" style={{ gap: 8 }}>
        {dirty && onDiscard ? (
          <Button variant="ghost" size="sm" onClick={onDiscard} disabled={saving}>
            Discard
          </Button>
        ) : null}
        <Button variant="primary" size="sm" onClick={onSave} loading={saving} disabled={!dirty || saving}>
          {label}
        </Button>
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- helper card */

export function HelperCard({
  title,
  icon: Icon,
  children,
}: {
  title: string;
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <Card pad>
      <div className="row" style={{ gap: 9, marginBottom: 8 }}>
        <span className="integration-icon" style={{ width: 30, height: 30 }}>
          <Icon size={15} />
        </span>
        <h3 style={{ fontSize: 13.5 }}>{title}</h3>
      </div>
      <div className="small muted" style={{ lineHeight: 1.6 }}>
        {children}
      </div>
    </Card>
  );
}

export function IntegrationRow({
  label,
  status,
  icon: Icon,
}: {
  label: string;
  status?: IntegrationStatus;
  icon: LucideIcon;
}) {
  return (
    <div className="integration-row">
      <span className="integration-icon">
        <Icon size={16} />
      </span>
      <div style={{ minWidth: 0 }}>
        <div className="small strong">{label}</div>
        <div className="xs muted truncate">{status?.label || "Not configured"}</div>
      </div>
      <div className="ml-auto">
        <Badge tone={status?.configured ? "green" : "muted"} dot>
          {status?.configured ? "Ready" : "Optional"}
        </Badge>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ tests */

export type ProviderTestKind = "llm" | "stt" | "tts" | "whatsapp";

type TestEntry = { loading: boolean; result: ProviderTestResult | null; error: string | null };

export function useProviderTest() {
  const [tests, setTests] = useState<Partial<Record<ProviderTestKind, TestEntry>>>({});

  const runTest = useCallback(async (kind: ProviderTestKind) => {
    setTests((prev) => ({ ...prev, [kind]: { loading: true, result: null, error: null } }));
    try {
      const result = await api.settings.test(kind);
      setTests((prev) => ({ ...prev, [kind]: { loading: false, result, error: null } }));
    } catch (error) {
      setTests((prev) => ({
        ...prev,
        [kind]: { loading: false, result: null, error: errorMessage(error) },
      }));
    }
  }, []);

  return { tests, runTest };
}

export function TestCard({
  title,
  description,
  icon: Icon,
  entry,
  onRun,
  actions,
}: {
  title: string;
  description?: string;
  icon: LucideIcon;
  entry?: TestEntry;
  onRun: () => void;
  actions?: ReactNode;
}) {
  const loading = entry?.loading ?? false;
  return (
    <Card pad>
      <div className="row-between" style={{ alignItems: "flex-start", gap: 12 }}>
        <div className="row" style={{ gap: 9, minWidth: 0 }}>
          <span className="integration-icon" style={{ width: 30, height: 30 }}>
            <Icon size={15} />
          </span>
          <div style={{ minWidth: 0 }}>
            <div className="small strong">{title}</div>
            {description ? <div className="hint">{description}</div> : null}
          </div>
        </div>
        <div className="row" style={{ gap: 6, flex: "none" }}>
          {actions}
          <Button variant="outline" size="sm" onClick={onRun} loading={loading} disabled={loading}>
            Test
          </Button>
        </div>
      </div>

      {entry?.error ? (
        <div className="small mt-2" style={{ color: "var(--danger)" }}>
          {entry.error}
        </div>
      ) : null}

      {entry?.result ? (
        <div style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
          <div className="row wrap" style={{ gap: 6 }}>
            <Badge tone={entry.result.ok ? "green" : "red"} dot>
              {entry.result.ok ? "Working" : "Failed"}
            </Badge>
            {entry.result.provider ? <Badge tone="brand">{entry.result.provider}</Badge> : null}
            {typeof entry.result.latency_ms === "number" ? (
              <Badge tone="muted">{entry.result.latency_ms} ms</Badge>
            ) : null}
            {entry.result.kind ? <span className="xs muted">{titleCase(entry.result.kind)}</span> : null}
          </div>
          <div className="small mt-2">{entry.result.message}</div>
          {entry.result.sample ? (
            <div
              className="mono mt-2"
              style={{
                background: "var(--surface-2)",
                padding: "8px 10px",
                borderRadius: "var(--radius-xs)",
                whiteSpace: "pre-wrap",
                overflowWrap: "anywhere",
              }}
            >
              {truncate(entry.result.sample, 260)}
            </div>
          ) : null}
        </div>
      ) : null}
    </Card>
  );
}

/* ---------------------------------------------------------------- webhooks */

export function WebhookRow({ label, url, hint }: { label: string; url: string; hint?: string }) {
  const [copied, copy] = useCopyToClipboard();
  return (
    <div style={{ padding: "9px 0", borderBottom: "1px solid color-mix(in srgb, var(--border) 55%, transparent)" }}>
      <div className="row-between" style={{ gap: 8 }}>
        <span className="small strong">{label}</span>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => copy(url)}
          icon={copied ? <Check size={12} /> : <Copy size={12} />}
        >
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <div className="mono muted truncate" title={url} style={{ marginTop: 2 }}>
        {url}
      </div>
      {hint ? <div className="hint" style={{ marginTop: 3 }}>{hint}</div> : null}
    </div>
  );
}

/** Resolve the four webhook URLs Meta/Twilio should call for this local app. */
export function webhookUrls(): { label: string; url: string; hint?: string }[] {
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return [
    { label: "WhatsApp (Meta Cloud API)", url: `${origin}/api/webhooks/whatsapp`, hint: "Callback URL · verify token from this screen" },
    { label: "Twilio Voice (incoming call)", url: `${origin}/api/webhooks/twilio/voice`, hint: "A call comes in → returns TwiML" },
    { label: "Twilio Voice (recording)", url: `${origin}/api/webhooks/twilio/voice/recording`, hint: "Recording status callback" },
    { label: "Twilio status callback", url: `${origin}/api/webhooks/twilio/status`, hint: "Message / call delivery status" },
  ];
}

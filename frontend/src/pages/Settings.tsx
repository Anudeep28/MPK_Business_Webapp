/** Settings page — business profile, AI, channels, data quality, localities, system. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { FlaskConical, Info, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import type { IntegrationStatus, SecretStatus } from "../lib/types";
import { useAsync } from "../lib/hooks";
import {
  Badge,
  Button,
  Card,
  ErrorState,
  LoadingBlock,
  Modal,
  PageHeader,
  Tabs,
  useToast,
} from "../components/ui";
import { errorMessage, sameValue } from "../components/ui-core/helpers";
import type { SettingsDraftProps } from "../components/ui-core/SettingsControls";
import SettingsBusinessTab from "../components/ui-core/SettingsBusinessTab";
import SettingsAiTab from "../components/ui-core/SettingsAiTab";
import SettingsWhatsAppTab from "../components/ui-core/SettingsWhatsAppTab";
import SettingsQualityTab from "../components/ui-core/SettingsQualityTab";
import SettingsLocalitiesTab from "../components/ui-core/SettingsLocalitiesTab";
import SettingsSystemTab from "../components/ui-core/SettingsSystemTab";

type TabKey = "business" | "ai" | "whatsapp" | "quality" | "localities" | "system";

const TAB_ITEMS: { value: TabKey; label: string }[] = [
  { value: "business", label: "Business" },
  { value: "ai", label: "AI & voice" },
  { value: "whatsapp", label: "WhatsApp & calls" },
  { value: "quality", label: "Data quality" },
  { value: "localities", label: "Localities" },
  { value: "system", label: "System" },
];

const TAB_LABELS: Record<TabKey, string> = {
  business: "Business",
  ai: "AI & voice",
  whatsapp: "WhatsApp & calls",
  quality: "Data quality",
  localities: "Localities",
  system: "System",
};

/** Only these keys are sent when that tab is saved. */
const TAB_KEYS: Record<TabKey, string[]> = {
  business: [
    "business_name",
    "business_tagline",
    "business_city",
    "owner_name",
    "owner_phone",
    "owner_email",
    "office_address",
    "default_language",
    "reply_languages",
    "auto_detect_language",
  ],
  ai: [
    "llm_provider",
    "llm_model",
    "deepseek_base_url",
    "openai_compatible_base_url",
    "openai_compatible_model",
    "ai_confidence_threshold",
    "ai_extraction_enabled",
    "enable_ai_replies",
    "require_reply_approval",
    "stt_provider",
    "tts_provider",
    "elevenlabs_stt_model",
    "elevenlabs_tts_model",
    "elevenlabs_voice_id",
    "elevenlabs_voice_id_hi",
    "elevenlabs_voice_id_mr",
  ],
  whatsapp: [
    "whatsapp_provider",
    "voice_provider",
    "meta_api_version",
    "meta_phone_number_id",
    "meta_waba_id",
    "meta_verify_token",
    "public_base_url",
    "twilio_account_sid",
    "twilio_whatsapp_from",
    "twilio_voice_from",
    "call_greeting_en",
    "call_greeting_hi",
    "call_greeting_mr",
  ],
  quality: [
    "dedupe_review_threshold",
    "dedupe_auto_merge_threshold",
    "match_min_score",
    "price_sanity_pct",
    "auto_merge_duplicates",
    "auto_archive_stale_days",
  ],
  localities: [],
  system: [],
};

/** Secrets each tab may write. */
const TAB_SECRET_KEYS: Record<TabKey, string[]> = {
  business: [],
  ai: ["deepseek_api_key", "openai_compatible_api_key", "elevenlabs_api_key"],
  whatsapp: ["meta_access_token", "meta_app_secret", "twilio_auth_token"],
  quality: [],
  localities: [],
  system: [],
};

export default function SettingsPage() {
  const toast = useToast();
  const settings = useAsync(() => api.settings.get(), []);
  const [tab, setTab] = useState<TabKey>("business");
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [loaded, setLoaded] = useState<Record<string, unknown>>({});
  const [secretDraft, setSecretDraft] = useState<Record<string, string>>({});
  const [savingTab, setSavingTab] = useState<TabKey | null>(null);
  const [clearTarget, setClearTarget] = useState<{ key: string; label: string } | null>(null);
  const [clearing, setClearing] = useState(false);

  // Re-hydrate the local draft whenever fresh settings arrive (initial load, save, refresh).
  useEffect(() => {
    if (!settings.data) return;
    setDraft({ ...settings.data.values });
    setLoaded({ ...settings.data.values });
    setSecretDraft({});
  }, [settings.data]);

  const secrets: Record<string, SecretStatus> = settings.data?.secrets ?? {};
  const integrations: Record<string, IntegrationStatus> = settings.data?.integrations ?? {};

  const setValue = useCallback((key: string, value: unknown) => {
    setDraft((prev) => ({ ...prev, [key]: value }));
  }, []);

  const setSecret = useCallback((key: string, value: string) => {
    setSecretDraft((prev) => ({ ...prev, [key]: value }));
  }, []);

  const dirtyByTab = useMemo(() => {
    const result = {} as Record<TabKey, boolean>;
    for (const key of Object.keys(TAB_KEYS) as TabKey[]) {
      const valueDirty = TAB_KEYS[key].some((settingKey) => !sameValue(draft[settingKey], loaded[settingKey]));
      const secretDirty = TAB_SECRET_KEYS[key].some((secretKey) => (secretDraft[secretKey] ?? "").trim().length > 0);
      result[key] = valueDirty || secretDirty;
    }
    return result;
  }, [draft, loaded, secretDraft]);

  const revertTab = useCallback(
    (tabKey: TabKey) => {
      setDraft((prev) => {
        const next = { ...prev };
        for (const key of TAB_KEYS[tabKey]) next[key] = loaded[key];
        return next;
      });
      setSecretDraft((prev) => {
        const next = { ...prev };
        for (const key of TAB_SECRET_KEYS[tabKey]) delete next[key];
        return next;
      });
    },
    [loaded],
  );

  const saveTab = async (tabKey: TabKey) => {
    const valuesPayload: Record<string, unknown> = {};
    for (const key of TAB_KEYS[tabKey]) {
      if (!sameValue(draft[key], loaded[key])) valuesPayload[key] = draft[key];
    }
    const secretsPayload: Record<string, string> = {};
    for (const key of TAB_SECRET_KEYS[tabKey]) {
      const value = (secretDraft[key] ?? "").trim();
      if (value) secretsPayload[key] = value;
    }
    if (Object.keys(valuesPayload).length === 0 && Object.keys(secretsPayload).length === 0) {
      toast.info("No changes to save");
      return;
    }

    setSavingTab(tabKey);
    try {
      const response = await api.settings.update(valuesPayload, secretsPayload, []);
      settings.setData(response);
      toast.success(`${TAB_LABELS[tabKey]} settings saved`);
    } catch (error) {
      toast.error(errorMessage(error, "Could not save settings"));
      // Reset this tab's edits to the last loaded values on failure.
      revertTab(tabKey);
    } finally {
      setSavingTab(null);
    }
  };

  const confirmClearSecret = async () => {
    if (!clearTarget) return;
    setClearing(true);
    try {
      const response = await api.settings.update({}, {}, [clearTarget.key]);
      settings.setData(response);
      toast.success(`${clearTarget.label} cleared`);
      setClearTarget(null);
    } catch (error) {
      toast.error(errorMessage(error, "Could not clear the secret"));
    } finally {
      setClearing(false);
    }
  };

  const tabProps: SettingsDraftProps = {
    values: draft,
    loaded,
    setValue,
    secrets,
    secretDraft,
    setSecret,
    onClearSecret: (key, label) => setClearTarget({ key, label }),
    integrations,
    dirty: dirtyByTab[tab],
    saving: savingTab === tab,
    onSave: () => void saveTab(tab),
    onDiscard: () => revertTab(tab),
  };

  const tabItems = TAB_ITEMS.map((item) => ({
    ...item,
    label: dirtyByTab[item.value] ? `${item.label} •` : item.label,
  }));

  if (settings.loading && !settings.data) {
    return (
      <div className="page">
        <PageHeader
          eyebrow="Workspace setup"
          title="Settings"
          subtitle="Business profile, AI providers and channel integrations."
        />
        <Card>
          <LoadingBlock label="Loading settings…" rows={8} />
        </Card>
      </div>
    );
  }

  if (!settings.data) {
    return (
      <div className="page">
        <PageHeader
          eyebrow="Workspace setup"
          title="Settings"
          subtitle="Business profile, AI providers and channel integrations."
        />
        <Card>
          <ErrorState message={settings.error ?? "Settings could not be loaded"} onRetry={settings.reload} />
        </Card>
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        eyebrow="Workspace setup"
        title="Settings"
        subtitle="Configure the business profile, AI providers, WhatsApp/call integrations and data-quality rules. Secrets are encrypted and never shown again after saving."
        actions={
          <>
            <div className="row wrap" style={{ gap: 6, marginRight: 4 }}>
              <Badge tone={integrations.llm?.configured ? "brand" : "muted"} dot>
                AI: {integrations.llm?.label || "rules"}
              </Badge>
              <Badge tone={integrations.whatsapp?.configured ? "green" : "muted"} dot>
                WhatsApp: {integrations.whatsapp?.label || "simulator"}
              </Badge>
              <Badge tone={integrations.voice?.configured ? "green" : "muted"} dot>
                Voice: {integrations.voice?.label || "simulated"}
              </Badge>
            </div>
            <Button
              variant="outline"
              size="sm"
              icon={<RefreshCw size={13} />}
              onClick={settings.reload}
              loading={settings.loading}
            >
              Reload
            </Button>
            <Link to="/simulator" className="btn btn-outline btn-sm">
              <FlaskConical size={14} /> Test console
            </Link>
          </>
        }
      />

      {settings.error ? (
        <Card pad className="mb-4">
          <div className="row-between">
            <span className="small" style={{ color: "var(--danger)" }}>
              Could not refresh settings: {settings.error}
            </span>
            <Button variant="outline" size="sm" onClick={settings.reload}>
              Retry
            </Button>
          </div>
        </Card>
      ) : null}

      {settings.data.env_overrides.length ? (
        <Card pad className="mb-4">
          <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <Info size={15} style={{ color: "var(--info)", flex: "none", marginTop: 2 }} />
            <span className="small muted">
              Pinned by environment variables and shown for reference:{" "}
              <span className="mono">{settings.data.env_overrides.join(", ")}</span>. Edit the environment to change
              these.
            </span>
          </div>
        </Card>
      ) : null}

      <div style={{ marginBottom: 16, overflowX: "auto" }}>
        <Tabs items={tabItems} value={tab} onChange={setTab} />
      </div>

      {tab === "business" ? <SettingsBusinessTab {...tabProps} /> : null}
      {tab === "ai" ? <SettingsAiTab {...tabProps} /> : null}
      {tab === "whatsapp" ? <SettingsWhatsAppTab {...tabProps} /> : null}
      {tab === "quality" ? <SettingsQualityTab {...tabProps} /> : null}
      {tab === "localities" ? <SettingsLocalitiesTab /> : null}
      {tab === "system" ? <SettingsSystemTab /> : null}

      <Modal
        open={clearTarget !== null}
        onClose={() => setClearTarget(null)}
        title="Clear saved secret?"
        sub={clearTarget?.label}
        footer={
          <>
            <Button variant="ghost" onClick={() => setClearTarget(null)} disabled={clearing}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void confirmClearSecret()} loading={clearing} disabled={clearing}>
              Clear secret
            </Button>
          </>
        }
      >
        <p className="small">
          The stored value for <strong>{clearTarget?.label}</strong> will be deleted from the local database. The
          feature that uses it will fall back to the built-in rules or the simulator. If the value comes from an
          environment variable, remove it there as well.
        </p>
      </Modal>
    </div>
  );
}

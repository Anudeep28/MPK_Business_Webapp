/** Settings → WhatsApp & calls tab. */
import { ExternalLink, MessageSquare, Phone, ShieldCheck, Webhook } from "lucide-react";
import { Link } from "react-router-dom";
import { Card, Button, CardHeader, FormSection } from "../ui";
import { asBool, asString } from "./helpers";
import { SelectField, SwitchRow, TextField, TextareaField } from "./FormControls";
import {
  HelperCard,
  IntegrationRow,
  SaveBar,
  SecretField,
  TestCard,
  useProviderTest,
  WebhookRow,
  webhookUrls,
  type SettingsDraftProps,
} from "./SettingsControls";

const WHATSAPP_PROVIDERS = [
  { value: "auto", label: "Auto (live if configured, else simulator)" },
  { value: "meta", label: "Meta WhatsApp Cloud API" },
  { value: "twilio", label: "Twilio WhatsApp" },
  { value: "simulator", label: "Simulator (test console only)" },
];

const VOICE_PROVIDERS = [
  { value: "auto", label: "Auto (Twilio if configured, else simulated)" },
  { value: "twilio", label: "Twilio Voice" },
  { value: "simulator", label: "Simulated calls" },
  { value: "disabled", label: "Disabled" },
];

function generateVerifyToken(): string {
  try {
    return globalThis.crypto.randomUUID().replace(/-/g, "");
  } catch {
    return `mpk${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
  }
}

export default function SettingsWhatsAppTab(props: SettingsDraftProps) {
  const { values, setValue, secrets, secretDraft, setSecret } = props;
  const { tests, runTest } = useProviderTest();
  const urls = webhookUrls();

  return (
    <div className="settings-grid">
      <Card>
        <CardHeader
          title="WhatsApp & calls"
          sub="Connect a live provider when you are ready. Until then the test console simulates the whole pipeline."
        />
        <div className="card-body" style={{ display: "grid", gap: 22 }}>
          <FormSection title="Providers" description="Which channel should the desk use for live traffic?">
            <div className="form-grid">
              <SelectField
                label="WhatsApp provider"
                value={asString(values.whatsapp_provider, "auto")}
                options={WHATSAPP_PROVIDERS}
                onChange={(value) => setValue("whatsapp_provider", value)}
              />
              <SelectField
                label="Voice provider"
                value={asString(values.voice_provider, "auto")}
                options={VOICE_PROVIDERS}
                onChange={(value) => setValue("voice_provider", value)}
              />
              <div className="span-2">
                <TextField
                  label="Public base URL"
                  type="url"
                  value={asString(values.public_base_url)}
                  onChange={(value) => setValue("public_base_url", value)}
                  placeholder="https://your-tunnel.example.com"
                  hint="Optional. The public HTTPS address of this app when using a tunnel; used for generated media links."
                />
              </div>
            </div>
          </FormSection>

          <FormSection
            title="Inbound photos"
            description="How photos and PDFs sent by buyers, sellers and brokers are handled."
          >
            <SwitchRow
              label="Auto-save inbound photos to the recent property"
              hint="When a seller or broker sends photos around a property offer, copy them to that property's photo gallery automatically. Buyer photos stay in the Inbox until you choose Save to property."
              checked={asBool(values.auto_attach_inbound_media, true)}
              onChange={(checked) => setValue("auto_attach_inbound_media", checked)}
            />
          </FormSection>

          <FormSection title="Meta WhatsApp Cloud API" description="App settings from developers.facebook.com.">
            <div className="form-grid">
              <TextField
                label="API version"
                value={asString(values.meta_api_version, "v23.0")}
                onChange={(value) => setValue("meta_api_version", value)}
                placeholder="v23.0"
              />
              <TextField
                label="Phone number ID"
                value={asString(values.meta_phone_number_id)}
                onChange={(value) => setValue("meta_phone_number_id", value)}
                placeholder="123456789012345"
              />
              <TextField
                label="WABA ID"
                value={asString(values.meta_waba_id)}
                onChange={(value) => setValue("meta_waba_id", value)}
                placeholder="WhatsApp Business Account ID"
              />
              <div>
                <TextField
                  label="Webhook verify token"
                  value={asString(values.meta_verify_token)}
                  onChange={(value) => setValue("meta_verify_token", value)}
                  placeholder="Click Generate, or type your own random phrase"
                  hint="A password you invent (not your access token or app secret). Paste the exact same value into Meta's webhook configuration."
                />
                <Button
                  variant="outline"
                  size="sm"
                  style={{ marginTop: 6 }}
                  onClick={() => setValue("meta_verify_token", generateVerifyToken())}
                >
                  Generate a random token
                </Button>
              </div>
              <div className="span-2">
                <SecretField
                  label="Access token"
                  status={secrets.meta_access_token}
                  value={secretDraft.meta_access_token ?? ""}
                  onChange={(value) => setSecret("meta_access_token", value)}
                  onClear={() => props.onClearSecret("meta_access_token", "Meta access token")}
                  hint="Long-lived system user token with WhatsApp messaging permissions."
                />
              </div>
              <div className="span-2">
                <SecretField
                  label="App secret"
                  status={secrets.meta_app_secret}
                  value={secretDraft.meta_app_secret ?? ""}
                  onChange={(value) => setSecret("meta_app_secret", value)}
                  onClear={() => props.onClearSecret("meta_app_secret", "Meta app secret")}
                  hint="Used to verify the X-Hub-Signature-256 header on webhooks."
                />
              </div>
            </div>
          </FormSection>

          <FormSection title="Twilio" description="For WhatsApp via Twilio and for phone calls.">
            <div className="form-grid">
              <TextField
                label="Account SID"
                value={asString(values.twilio_account_sid)}
                onChange={(value) => setValue("twilio_account_sid", value)}
                placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
              />
              <TextField
                label="WhatsApp from"
                value={asString(values.twilio_whatsapp_from)}
                onChange={(value) => setValue("twilio_whatsapp_from", value)}
                placeholder="whatsapp:+14155238886"
              />
              <TextField
                label="Voice from"
                value={asString(values.twilio_voice_from)}
                onChange={(value) => setValue("twilio_voice_from", value)}
                placeholder="+912012345678"
              />
              <div className="span-2">
                <SecretField
                  label="Auth token"
                  status={secrets.twilio_auth_token}
                  value={secretDraft.twilio_auth_token ?? ""}
                  onChange={(value) => setSecret("twilio_auth_token", value)}
                  onClear={() => props.onClearSecret("twilio_auth_token", "Twilio auth token")}
                  hint="Also used to validate Twilio webhook signatures."
                />
              </div>
            </div>
          </FormSection>

          <FormSection
            title="Website enquiry form"
            description="Let the business website send leads into this CRM. The endpoint is public through the tunnel, rate-limited and never returns customer data."
          >
            <div style={{ display: "grid", gap: 10 }}>
              <SwitchRow
                label="Accept website enquiries"
                hint="POST /api/public/enquiry — disable if you are not using the website form yet."
                checked={asBool(values.website_form_enabled, true)}
                onChange={(checked) => setValue("website_form_enabled", checked)}
              />
              <div className="hint">
                Endpoint:{" "}
                <span className="mono">
                  {(asString(values.public_base_url) || window.location.origin).replace(/\/$/, "")}
                  /api/public/enquiry
                </span>
                <br />
                Paste the HTML/fetch snippet from <span className="mono">docs/WEBSITE_FORM.md</span> into the website.
              </div>
            </div>
          </FormSection>

          <FormSection
            title="Call greetings"
            description="Spoken before recording starts. Use the {business} placeholder for your business name."
          >
            <div style={{ display: "grid", gap: 14 }}>
              <TextareaField
                label="English greeting"
                rows={2}
                value={asString(values.call_greeting_en)}
                onChange={(value) => setValue("call_greeting_en", value)}
                placeholder="Hello, thank you for calling {business}. How may I help you?"
              />
              <TextareaField
                label="Hindi greeting"
                rows={2}
                value={asString(values.call_greeting_hi)}
                onChange={(value) => setValue("call_greeting_hi", value)}
                placeholder="Namaste, {business} mein aapka swagat hai…"
              />
              <TextareaField
                label="Marathi greeting"
                rows={2}
                value={asString(values.call_greeting_mr)}
                onChange={(value) => setValue("call_greeting_mr", value)}
                placeholder="Namaskar, {business} madhe aaple swagat aahe…"
              />
            </div>
          </FormSection>

          <SaveBar
            dirty={props.dirty}
            saving={props.saving}
            onSave={props.onSave}
            onDiscard={props.onDiscard}
            label="Save WhatsApp & call settings"
          />
        </div>
      </Card>

      <div style={{ display: "grid", gap: 14, alignContent: "start", position: "sticky", top: 86 }}>
        <Card pad>
          <div className="row" style={{ gap: 9, marginBottom: 4 }}>
            <span className="integration-icon" style={{ width: 30, height: 30 }}>
              <Webhook size={15} />
            </span>
            <h3 style={{ fontSize: 13.5 }}>Webhook URLs</h3>
          </div>
          <div className="hint" style={{ marginBottom: 6 }}>
            Paste these into Meta / Twilio. They point at this app's origin.
          </div>
          {urls.map((entry) => (
            <WebhookRow key={entry.label} label={entry.label} url={entry.url} hint={entry.hint} />
          ))}
          <div className="small muted" style={{ marginTop: 10 }}>
            Webhooks need a public HTTPS URL, so run a tunnel such as <span className="mono">cloudflared</span> or{" "}
            <span className="mono">ngrok</span> while the app itself stays local. Then set the same tunnel origin in
            “Public base URL”.
          </div>
        </Card>

        <HelperCard title="Tunnel quick start" icon={ExternalLink}>
          <div className="mono" style={{ fontSize: 11.5, lineHeight: 1.7 }}>
            cloudflared tunnel --url http://127.0.0.1:8787
          </div>
          <div style={{ marginTop: 6 }}>
            Copy the generated https://…trycloudflare.com origin, put it in Public base URL and in the Meta / Twilio
            consoles. The simulator keeps working even without a tunnel.
          </div>
        </HelperCard>

        <TestCard
          title="Test WhatsApp provider"
          description="Verifies the configured provider without sending a real message."
          icon={MessageSquare}
          entry={tests.whatsapp}
          onRun={() => void runTest("whatsapp")}
        />

        <Card pad>
          <div className="row" style={{ gap: 9, marginBottom: 6 }}>
            <span className="integration-icon" style={{ width: 30, height: 30 }}>
              <ShieldCheck size={15} />
            </span>
            <h3 style={{ fontSize: 13.5 }}>Integration status</h3>
          </div>
          <IntegrationRow label="WhatsApp" icon={MessageSquare} status={props.integrations.whatsapp} />
          <IntegrationRow label="Voice calls" icon={Phone} status={props.integrations.voice} />
          <div className="mt-4">
            <Link to="/simulator" className="btn btn-outline btn-sm">
              Open test console
            </Link>
          </div>
        </Card>
      </div>
    </div>
  );
}

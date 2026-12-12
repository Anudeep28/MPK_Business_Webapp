/** Settings → AI & voice tab. */
import { KeyRound, Mic, Sparkles, Volume2 } from "lucide-react";
import { Card, CardHeader, FormSection } from "../ui";
import { asBool, asNumber, asString } from "./helpers";
import { NumberField, SelectField, SwitchRow, TextField } from "./FormControls";
import {
  HelperCard,
  IntegrationRow,
  SaveBar,
  SecretField,
  TestCard,
  useProviderTest,
  type SettingsDraftProps,
} from "./SettingsControls";

const LLM_PROVIDERS = [
  { value: "auto", label: "Auto (best configured)" },
  { value: "deepseek", label: "DeepSeek" },
  { value: "openai_compatible", label: "OpenAI-compatible (Ollama / vLLM)" },
  { value: "heuristic", label: "Built-in rules (no LLM)" },
  { value: "disabled", label: "Disabled" },
];

const STT_PROVIDERS = [
  { value: "auto", label: "Auto (best configured)" },
  { value: "elevenlabs", label: "ElevenLabs Scribe" },
  { value: "local", label: "Local (faster-whisper, if installed)" },
  { value: "disabled", label: "Disabled" },
];

const TTS_PROVIDERS = [
  { value: "auto", label: "Auto (best configured)" },
  { value: "elevenlabs", label: "ElevenLabs" },
  { value: "local", label: "Local (if installed)" },
  { value: "disabled", label: "Disabled" },
];

export default function SettingsAiTab(props: SettingsDraftProps) {
  const { values, setValue, secrets, secretDraft, setSecret } = props;
  const { tests, runTest } = useProviderTest();

  return (
    <div className="settings-grid">
      <Card>
        <CardHeader
          title="AI & voice providers"
          sub="Everything is optional — the desk works without any API keys using built-in rules."
        />
        <div className="card-body" style={{ display: "grid", gap: 22 }}>
          <FormSection title="Reasoning provider" description="Used to extract property/requirement details and draft replies.">
            <div className="form-grid">
              <SelectField
                label="LLM provider"
                value={asString(values.llm_provider, "auto")}
                options={LLM_PROVIDERS}
                onChange={(value) => setValue("llm_provider", value)}
              />
              <TextField
                label="Model"
                value={asString(values.llm_model, "deepseek-chat")}
                onChange={(value) => setValue("llm_model", value)}
                placeholder="deepseek-chat"
              />
              <NumberField
                label="Extraction confidence threshold"
                value={asNumber(values.ai_confidence_threshold, 0.6)}
                onChange={(value) => setValue("ai_confidence_threshold", value)}
                min={0}
                max={1}
                hint="Below this (0–1) the extraction is flagged for human review instead of being trusted."
              />
            </div>
          </FormSection>

          <FormSection title="DeepSeek" description="Cloud LLM — enter a key to unlock better extraction and replies.">
            <div className="form-grid">
              <div className="span-2">
                <TextField
                  label="Base URL"
                  type="url"
                  value={asString(values.deepseek_base_url, "https://api.deepseek.com")}
                  onChange={(value) => setValue("deepseek_base_url", value)}
                  placeholder="https://api.deepseek.com"
                />
              </div>
              <div className="span-2">
                <SecretField
                  label="DeepSeek API key"
                  status={secrets.deepseek_api_key}
                  value={secretDraft.deepseek_api_key ?? ""}
                  onChange={(value) => setSecret("deepseek_api_key", value)}
                  onClear={() => props.onClearSecret("deepseek_api_key", "DeepSeek API key")}
                  hint="Stored encrypted in the local database. Never shown again in plain text."
                />
              </div>
            </div>
          </FormSection>

          <FormSection
            title="OpenAI-compatible endpoint"
            description="For a fully local model (Ollama, vLLM, LM Studio) that exposes /chat/completions."
          >
            <div className="form-grid">
              <TextField
                label="Base URL"
                type="url"
                value={asString(values.openai_compatible_base_url)}
                onChange={(value) => setValue("openai_compatible_base_url", value)}
                placeholder="http://127.0.0.1:11434/v1"
              />
              <TextField
                label="Model name"
                value={asString(values.openai_compatible_model)}
                onChange={(value) => setValue("openai_compatible_model", value)}
                placeholder="qwen2.5:14b"
              />
              <div className="span-2">
                <SecretField
                  label="API key (optional)"
                  status={secrets.openai_compatible_api_key}
                  value={secretDraft.openai_compatible_api_key ?? ""}
                  onChange={(value) => setSecret("openai_compatible_api_key", value)}
                  onClear={() => props.onClearSecret("openai_compatible_api_key", "compatible LLM API key")}
                  hint="Local servers usually do not need a key; set one if your proxy requires it."
                />
              </div>
            </div>
          </FormSection>

          <FormSection title="Extraction & replies" description="Controls what happens automatically when a message arrives.">
            <div style={{ display: "grid" }}>
              <SwitchRow
                label="Extract property & requirement data"
                hint="Run the AI/rules extractor on every inbound message and call transcript."
                checked={asBool(values.ai_extraction_enabled, true)}
                onChange={(checked) => setValue("ai_extraction_enabled", checked)}
              />
              <SwitchRow
                label="Skip AI for obvious personal chat"
                hint="Opt-in cost/privacy saver: messages with no property keywords, Pune locality or price/area pattern are stored as general chat without calling the LLM. Existing sellers/buyers are always processed."
                checked={asBool(values.business_keyword_prefilter, false)}
                onChange={(checked) => setValue("business_keyword_prefilter", checked)}
              />
              <SwitchRow
                label="Enable AI reply drafting"
                hint="Draft a WhatsApp reply for each relevant inbound message."
                checked={asBool(values.enable_ai_replies, true)}
                onChange={(checked) => setValue("enable_ai_replies", checked)}
              />
              <SwitchRow
                label="Require reply approval"
                hint="Recommended: every drafted reply waits in the Inbox until you approve it."
                checked={asBool(values.require_reply_approval, true)}
                onChange={(checked) => setValue("require_reply_approval", checked)}
              />
            </div>
          </FormSection>

          <FormSection title="Speech (STT / TTS)" description="Voice notes in, spoken replies out. ElevenLabs is optional.">
            <div className="form-grid">
              <SelectField
                label="Speech-to-text provider"
                value={asString(values.stt_provider, "auto")}
                options={STT_PROVIDERS}
                onChange={(value) => setValue("stt_provider", value)}
              />
              <SelectField
                label="Text-to-speech provider"
                value={asString(values.tts_provider, "auto")}
                options={TTS_PROVIDERS}
                onChange={(value) => setValue("tts_provider", value)}
              />
              <div className="span-2">
                <SecretField
                  label="ElevenLabs API key"
                  status={secrets.elevenlabs_api_key}
                  value={secretDraft.elevenlabs_api_key ?? ""}
                  onChange={(value) => setSecret("elevenlabs_api_key", value)}
                  onClear={() => props.onClearSecret("elevenlabs_api_key", "ElevenLabs API key")}
                  hint="Unlocks voice-note transcription (Scribe) and spoken replies."
                />
              </div>
              <TextField
                label="STT model"
                value={asString(values.elevenlabs_stt_model, "scribe_v1")}
                onChange={(value) => setValue("elevenlabs_stt_model", value)}
                placeholder="scribe_v1"
              />
              <TextField
                label="TTS model"
                value={asString(values.elevenlabs_tts_model, "eleven_multilingual_v2")}
                onChange={(value) => setValue("elevenlabs_tts_model", value)}
                placeholder="eleven_multilingual_v2"
              />
              <TextField
                label="Default voice ID"
                value={asString(values.elevenlabs_voice_id)}
                onChange={(value) => setValue("elevenlabs_voice_id", value)}
                placeholder="Voice ID for English replies"
              />
              <TextField
                label="Hindi voice ID"
                value={asString(values.elevenlabs_voice_id_hi)}
                onChange={(value) => setValue("elevenlabs_voice_id_hi", value)}
                placeholder="Optional voice for हिंदी"
              />
              <TextField
                label="Marathi voice ID"
                value={asString(values.elevenlabs_voice_id_mr)}
                onChange={(value) => setValue("elevenlabs_voice_id_mr", value)}
                placeholder="Optional voice for मराठी"
              />
            </div>
          </FormSection>

          <SaveBar
            dirty={props.dirty}
            saving={props.saving}
            onSave={props.onSave}
            onDiscard={props.onDiscard}
            label="Save AI settings"
          />
        </div>
      </Card>

      <div style={{ display: "grid", gap: 14, alignContent: "start", position: "sticky", top: 86 }}>
        <HelperCard title="How AI works here" icon={Sparkles}>
          <p>
            <strong>No keys:</strong> a built-in rules extractor reads Hinglish property messages and still normalises
            prices, areas, phone numbers and localities.
          </p>
          <p style={{ marginTop: 6 }}>
            <strong>DeepSeek key:</strong> improves extraction quality (JSON mode) and drafts better WhatsApp replies.
          </p>
          <p style={{ marginTop: 6 }}>
            <strong>ElevenLabs key:</strong> adds speech-to-text for voice notes and text-to-speech for spoken replies.
          </p>
          <p style={{ marginTop: 6 }} className="xs">
            Tests use the <em>saved</em> settings — save first, then test.
          </p>
        </HelperCard>

        <TestCard
          title="Test LLM"
          description="Sends a tiny extraction prompt to the configured model."
          icon={Sparkles}
          entry={tests.llm}
          onRun={() => void runTest("llm")}
        />
        <TestCard
          title="Test STT"
          description="Checks that speech-to-text is configured and reachable."
          icon={Mic}
          entry={tests.stt}
          onRun={() => void runTest("stt")}
        />
        <TestCard
          title="Test TTS"
          description="Checks that a text-to-speech voice is available."
          icon={Volume2}
          entry={tests.tts}
          onRun={() => void runTest("tts")}
        />

        <Card pad>
          <div className="row" style={{ gap: 9, marginBottom: 6 }}>
            <span className="integration-icon" style={{ width: 30, height: 30 }}>
              <KeyRound size={15} />
            </span>
            <h3 style={{ fontSize: 13.5 }}>Integration status</h3>
          </div>
          <IntegrationRow label="Language model" icon={Sparkles} status={props.integrations.llm} />
          <IntegrationRow label="Speech-to-text" icon={Mic} status={props.integrations.stt} />
          <IntegrationRow label="Text-to-speech" icon={Volume2} status={props.integrations.tts} />
        </Card>
      </div>
    </div>
  );
}

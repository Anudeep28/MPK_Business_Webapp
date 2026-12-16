/** Settings → Business tab. */
import { Building2, Languages, Phone } from "lucide-react";
import { Card, CardHeader, FormSection } from "../ui";
import { asBool, asString, asStringList } from "./helpers";
import { CheckboxGroup, LANGUAGE_OPTIONS, SelectField, SwitchRow, TextField, TextareaField } from "./FormControls";
import { HelperCard, SaveBar, type SettingsDraftProps } from "./SettingsControls";

export default function SettingsBusinessTab(props: SettingsDraftProps) {
  const { values, setValue } = props;

  return (
    <div className="settings-grid">
      <Card>
        <CardHeader
          title="Business profile"
          sub="How your business introduces itself to customers and in shared listings."
        />
        <div className="card-body" style={{ display: "grid", gap: 22 }}>
          <FormSection title="Identity" description="Used in WhatsApp replies, call greetings and the dashboard.">
            <div className="form-grid">
              <TextField
                label="Business name"
                required
                value={asString(values.business_name, "MPK Realty")}
                onChange={(value) => setValue("business_name", value)}
                placeholder="MPK Realty"
              />
              <TextField
                label="Tagline"
                value={asString(values.business_tagline)}
                onChange={(value) => setValue("business_tagline", value)}
                placeholder="Property consultants - Pune"
              />
              <TextField
                label="City"
                value={asString(values.business_city, "Pune")}
                onChange={(value) => setValue("business_city", value)}
                placeholder="Pune"
                hint="Default city for new localities and listings."
              />
            </div>
          </FormSection>

          <FormSection title="Owner contact" description="So customers and partners know who to reach.">
            <div className="form-grid">
              <TextField
                label="Owner name"
                value={asString(values.owner_name)}
                onChange={(value) => setValue("owner_name", value)}
                placeholder="e.g. Praveen Kulkarni"
              />
              <TextField
                label="Owner phone"
                type="tel"
                value={asString(values.owner_phone)}
                onChange={(value) => setValue("owner_phone", value)}
                placeholder="+9198xxxxxxxx"
                hint="E.164 format, e.g. +919876543210."
              />
              <div className="span-2">
                <TextField
                  label="Owner email"
                  type="email"
                  value={asString(values.owner_email)}
                  onChange={(value) => setValue("owner_email", value)}
                  placeholder="owner@example.com"
                />
              </div>
              <div className="span-2">
                <TextareaField
                  label="Office address"
                  rows={2}
                  value={asString(values.office_address)}
                  onChange={(value) => setValue("office_address", value)}
                  placeholder="Office address in Pune"
                />
              </div>
            </div>
          </FormSection>

          <FormSection title="Languages" description="The desk can answer in Hindi and Marathi as well as English.">
            <div className="form-grid">
              <SelectField
                label="Default language"
                value={asString(values.default_language, "en")}
                options={LANGUAGE_OPTIONS}
                onChange={(value) => setValue("default_language", value)}
                hint="Used when the language cannot be detected."
              />
              <div className="span-2">
                <CheckboxGroup
                  label="Reply languages"
                  values={asStringList(values.reply_languages)}
                  options={LANGUAGE_OPTIONS}
                  onChange={(next) =>
                    // Keep a canonical order so re-checking a box does not look like an edit.
                    setValue(
                      "reply_languages",
                      LANGUAGE_OPTIONS.map((option) => option.value).filter((value) => next.includes(value)),
                    )
                  }
                  hint="Customers may write in any of these languages; AI replies are drafted in the customer's language."
                />
              </div>
              <div className="span-2">
                <SwitchRow
                  label="Detect language automatically"
                  hint="Identify Hindi / Marathi / English from the message text; otherwise the default language is used."
                  checked={asBool(values.auto_detect_language, true)}
                  onChange={(checked) => setValue("auto_detect_language", checked)}
                />
              </div>
            </div>
          </FormSection>

          <SaveBar
            dirty={props.dirty}
            saving={props.saving}
            onSave={props.onSave}
            onDiscard={props.onDiscard}
            label="Save business settings"
          />
        </div>
      </Card>

      <div style={{ display: "grid", gap: 14, alignContent: "start", position: "sticky", top: 86 }}>
        <HelperCard title="Why this matters" icon={Building2}>
          Your business name replaces the <span className="mono">{"{business}"}</span> placeholder in call greetings and
          is used whenever a listing is shared with a buyer. Owner contact details appear on shared matches.
        </HelperCard>
        <HelperCard title="Owner & office" icon={Phone}>
          These details are for your records and for sharing with customers on requests. They are never sent to any AI
          provider unless you ask a question about them.
        </HelperCard>
        <HelperCard title="Language behaviour" icon={Languages}>
          WhatsApp replies are drafted in the language of the incoming message when AI replies are enabled. Hindi and
          Marathi are supported in both extraction and reply drafting; the rules-only extractor handles common
          Hinglish property phrases too.
        </HelperCard>
      </div>
    </div>
  );
}

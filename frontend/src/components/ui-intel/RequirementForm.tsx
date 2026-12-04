/** Add / edit requirement modal, shared by the Requirements page. */
import { useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { UserPlus } from "lucide-react";
import { api } from "../../lib/api";
import type { ContactListItem, Locality, Page, Requirement } from "../../lib/types";
import { formatPriceShort } from "../../lib/format";
import { useAsync } from "../../lib/hooks";
import {
  Badge,
  Button,
  Field,
  FormSection,
  Input,
  LoadingBlock,
  Modal,
  SearchInput,
  Select,
  Textarea,
  useToast,
} from "../ui";
import { BHK_OPTIONS, FURNISHING_OPTIONS, PROPERTY_TYPE_OPTIONS, PURPOSE_OPTIONS, URGENCY_OPTIONS, errorMessage, parseNumberInput } from "./utils";
import { ChipToggle, TagInput } from "./shared";

export function RequirementFormModal({
  open,
  requirement,
  localities,
  onClose,
  onSaved,
}: {
  open: boolean;
  requirement: Requirement | null;
  localities: Locality[];
  onClose: () => void;
  onSaved: (requirement: Requirement) => void;
}) {
  const toast = useToast();
  const prefix = useId();
  const editing = Boolean(requirement);
  const [intent, setIntent] = useState("buy");
  const [propertyTypes, setPropertyTypes] = useState<string[]>([]);
  const [localitiesValue, setLocalitiesValue] = useState<string[]>([]);
  const [bhk, setBhk] = useState<number[]>([]);
  const [budgetMin, setBudgetMin] = useState("");
  const [budgetMax, setBudgetMax] = useState("");
  const [areaMin, setAreaMin] = useState("");
  const [areaMax, setAreaMax] = useState("");
  const [furnishing, setFurnishing] = useState("");
  const [urgency, setUrgency] = useState("");
  const [purpose, setPurpose] = useState("");
  const [possessionBy, setPossessionBy] = useState("");
  const [notes, setNotes] = useState("");
  const [contactId, setContactId] = useState("");
  const [contactSearch, setContactSearch] = useState("");
  const [newContactMode, setNewContactMode] = useState(false);
  const [newContactName, setNewContactName] = useState("");
  const [newContactPhone, setNewContactPhone] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const contacts = useAsync<Page<ContactListItem> | null>(
    () =>
      open
        ? api.contacts.list({ page_size: 200, q: contactSearch.trim() || undefined })
        : Promise.resolve(null),
    [open, contactSearch],
  );

  useEffect(() => {
    if (!open) return;
    setIntent(requirement?.intent ?? "buy");
    setPropertyTypes(requirement?.property_types ?? []);
    setLocalitiesValue(requirement?.localities ?? []);
    setBhk(requirement?.bhk ?? []);
    setBudgetMin(requirement?.budget_min ? String(requirement.budget_min) : "");
    setBudgetMax(requirement?.budget_max ? String(requirement.budget_max) : "");
    setAreaMin(requirement?.area_min_sqft ? String(requirement.area_min_sqft) : "");
    setAreaMax(requirement?.area_max_sqft ? String(requirement.area_max_sqft) : "");
    setFurnishing(requirement?.furnishing ?? "");
    setUrgency(requirement?.urgency ?? "");
    setPurpose(requirement?.purpose ?? "");
    setPossessionBy(requirement?.possession_by ? requirement.possession_by.slice(0, 10) : "");
    setNotes(requirement?.notes ?? "");
    setContactId(requirement?.contact_id ? String(requirement.contact_id) : "");
    setContactSearch("");
    setNewContactMode(false);
    setNewContactName("");
    setNewContactPhone("");
    setError(null);
  }, [open, requirement]);

  const suggestions = useMemo(
    () => localities.filter((locality) => locality.is_active !== false).map((locality) => locality.name),
    [localities],
  );

  const parsedBudgetMin = parseNumberInput(budgetMin);
  const parsedBudgetMax = parseNumberInput(budgetMax);
  const budgetHint =
    parsedBudgetMin || parsedBudgetMax
      ? [
          parsedBudgetMin ? formatPriceShort(parsedBudgetMin) : "No minimum",
          "to",
          parsedBudgetMax ? formatPriceShort(parsedBudgetMax) : "No maximum",
        ].join(" ")
      : "Rupees, e.g. 8500000 = ₹85 L · 25000 for monthly rent";

  const contactOptions = useMemo(() => {
    const items = contacts.data?.items ?? [];
    const options = items.map((contact) => ({
      value: String(contact.id),
      label: `${contact.name || "Unnamed contact"}${contact.phone_e164 ? ` · ${contact.phone_e164}` : ""}`,
    }));
    if (requirement?.contact_id && !options.some((option) => option.value === String(requirement.contact_id))) {
      options.unshift({
        value: String(requirement.contact_id),
        label: `${requirement.contact_name || `Contact #${requirement.contact_id}`}${requirement.contact_phone ? ` · ${requirement.contact_phone}` : ""}`,
      });
    }
    return options;
  }, [contacts.data, requirement]);

  const toggleValue = <T,>(values: T[], value: T, setter: (next: T[]) => void) => {
    setter(values.includes(value) ? values.filter((item) => item !== value) : [...values, value]);
  };

  const save = async () => {
    setError(null);
    if (parsedBudgetMin !== null && parsedBudgetMax !== null && parsedBudgetMin > parsedBudgetMax) {
      setError("Minimum budget cannot be greater than maximum budget.");
      return;
    }
    const parsedAreaMin = parseNumberInput(areaMin);
    const parsedAreaMax = parseNumberInput(areaMax);
    if (parsedAreaMin !== null && parsedAreaMax !== null && parsedAreaMin > parsedAreaMax) {
      setError("Minimum area cannot be greater than maximum area.");
      return;
    }
    if (newContactMode && !newContactPhone.trim()) {
      setError("Enter a phone number to create the new contact, or pick an existing contact.");
      return;
    }
    setSaving(true);
    try {
      let resolvedContactId: number | null = contactId ? Number(contactId) : null;
      if (newContactMode) {
        const created = await api.contacts.create({
          name: newContactName.trim() || null,
          phone_raw: newContactPhone.trim(),
          roles: ["buyer"],
          source_channel: "manual",
        });
        resolvedContactId = created.id;
      }
      const payload: Record<string, unknown> = {
        intent,
        contact_id: resolvedContactId,
        property_types: propertyTypes,
        localities: localitiesValue,
        bhk,
        budget_min: parsedBudgetMin,
        budget_max: parsedBudgetMax,
        area_min_sqft: parsedAreaMin,
        area_max_sqft: parsedAreaMax,
        furnishing: furnishing || null,
        urgency: urgency || null,
        purpose: purpose || null,
        possession_by: possessionBy || null,
        notes: notes.trim() || null,
      };
      const saved = editing && requirement
        ? await api.requirements.update(requirement.id, payload)
        : await api.requirements.create(payload);
      toast.success(editing ? "Requirement updated." : "Requirement added.");
      onSaved(saved);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={saving ? () => undefined : onClose}
      title={editing ? "Edit requirement" : "Add buyer requirement"}
      sub={
        editing
          ? "Changes are saved to this buyer requirement. Matching scores refresh on the next match run."
          : "Capture what the buyer or tenant is looking for. Localities and prices are normalised by the server."
      }
      wide
      footer={
        <>
          {error ? <span className="intel-error-text" style={{ marginRight: "auto" }} role="alert">{error}</span> : null}
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" onClick={save} loading={saving}>
            {editing ? "Save changes" : "Add requirement"}
          </Button>
        </>
      }
    >
      <FormSection title="Looking for" description="Intent and property preferences for this requirement.">
        <div className="form-grid">
          <Field label="Intent" htmlFor={`${prefix}-intent`} required>
            <Select id={`${prefix}-intent`} value={intent} onChange={(event) => setIntent(event.target.value)}>
              <option value="buy">Buy</option>
              <option value="rent">Rent</option>
            </Select>
          </Field>
          <Field label="Furnishing" htmlFor={`${prefix}-furnishing`}>
            <Select id={`${prefix}-furnishing`} value={furnishing} onChange={(event) => setFurnishing(event.target.value)}>
              <option value="">Any furnishing</option>
              {FURNISHING_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="mt-4">
          <Field label="Property types">
            <div className="intel-form-chips">
              {PROPERTY_TYPE_OPTIONS.map((option) => (
                <ChipToggle
                  key={option.value}
                  label={option.label}
                  active={propertyTypes.includes(option.value)}
                  onToggle={() => toggleValue(propertyTypes, option.value, setPropertyTypes)}
                />
              ))}
            </div>
          </Field>
        </div>
        <div className="mt-4">
          <Field label="BHK preference">
            <div className="intel-form-chips">
              {BHK_OPTIONS.map((option) => (
                <ChipToggle
                  key={option.value}
                  label={option.label}
                  active={bhk.includes(option.value)}
                  onToggle={() => toggleValue(bhk, option.value, setBhk)}
                />
              ))}
            </div>
          </Field>
        </div>
      </FormSection>

      <FormSection title="Budget and area" description="Amounts in rupees. Leave a field empty for no limit.">
        <div className="form-grid">
          <Field label="Budget minimum" htmlFor={`${prefix}-budget-min`}>
            <Input
              id={`${prefix}-budget-min`}
              type="number"
              min={0}
              inputMode="numeric"
              placeholder="e.g. 5000000"
              value={budgetMin}
              onChange={(event) => setBudgetMin(event.target.value)}
            />
          </Field>
          <Field label="Budget maximum" htmlFor={`${prefix}-budget-max`}>
            <Input
              id={`${prefix}-budget-max`}
              type="number"
              min={0}
              inputMode="numeric"
              placeholder="e.g. 8500000"
              value={budgetMax}
              onChange={(event) => setBudgetMax(event.target.value)}
            />
          </Field>
        </div>
        <div className="intel-hint-money mt-2">{budgetHint}</div>
        <div className="form-grid mt-2">
          <Field label="Area minimum (sq ft)" htmlFor={`${prefix}-area-min`}>
            <Input
              id={`${prefix}-area-min`}
              type="number"
              min={0}
              inputMode="numeric"
              placeholder="e.g. 650"
              value={areaMin}
              onChange={(event) => setAreaMin(event.target.value)}
            />
          </Field>
          <Field label="Area maximum (sq ft)" htmlFor={`${prefix}-area-max`}>
            <Input
              id={`${prefix}-area-max`}
              type="number"
              min={0}
              inputMode="numeric"
              placeholder="e.g. 1100"
              value={areaMax}
              onChange={(event) => setAreaMax(event.target.value)}
            />
          </Field>
        </div>
        <div className="form-grid mt-2">
          <Field label="Possession by" htmlFor={`${prefix}-possession`} hint="Deadline the buyer needs possession by.">
            <Input
              id={`${prefix}-possession`}
              type="date"
              value={possessionBy}
              onChange={(event) => setPossessionBy(event.target.value)}
            />
          </Field>
          <Field label="Urgency" htmlFor={`${prefix}-urgency`}>
            <Select id={`${prefix}-urgency`} value={urgency} onChange={(event) => setUrgency(event.target.value)}>
              <option value="">Not specified</option>
              {URGENCY_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </FormSection>

      <FormSection title="Localities" description="Type any Pune locality; suggestions come from your locality list.">
        <TagInput
          values={localitiesValue}
          onChange={setLocalitiesValue}
          suggestions={suggestions}
          placeholder="e.g. Kothrud"
          ariaLabel="Add preferred locality"
        />
      </FormSection>

      <FormSection title="Buyer contact" description="Link this requirement to a contact, or create one from a phone number.">
        <div className="row wrap gap-2" style={{ marginBottom: 10 }}>
          <ChipToggle
            label={newContactMode ? "Creating new contact" : "Add new contact"}
            active={newContactMode}
            onToggle={() => setNewContactMode(!newContactMode)}
          />
          {newContactMode ? (
            <Badge tone="accent">
              <UserPlus size={11} /> New contact
            </Badge>
          ) : null}
        </div>
        {newContactMode ? (
          <div className="form-grid">
            <Field label="Contact name" htmlFor={`${prefix}-contact-name`}>
              <Input
                id={`${prefix}-contact-name`}
                value={newContactName}
                placeholder="e.g. Rohan Deshmukh"
                onChange={(event) => setNewContactName(event.target.value)}
              />
            </Field>
            <Field label="Phone" htmlFor={`${prefix}-contact-phone`} hint="Normalised to +91 E.164 on save.">
              <Input
                id={`${prefix}-contact-phone`}
                value={newContactPhone}
                inputMode="tel"
                placeholder="+9198…"
                onChange={(event) => setNewContactPhone(event.target.value)}
              />
            </Field>
          </div>
        ) : (
          <>
            <SearchInput
              value={contactSearch}
              onChange={setContactSearch}
              placeholder="Search contacts by name or phone…"
            />
            <div className="mt-2">
              {contacts.loading ? (
                <LoadingBlock label="Loading contacts…" />
              ) : contacts.error ? (
                <div className="intel-error-text">Contacts could not be loaded: {contacts.error}</div>
              ) : (
                <Field label="Existing contact" htmlFor={`${prefix}-contact`}>
                  <Select id={`${prefix}-contact`} value={contactId} onChange={(event) => setContactId(event.target.value)}>
                    <option value="">No contact linked</option>
                    {contactOptions.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </div>
            <div className="small muted mt-2">
              <Link to="/inbox">Open Inbox</Link> to find a buyer you spoke to recently.
            </div>
          </>
        )}
      </FormSection>

      <FormSection title="Notes and purpose">
        <div className="form-grid">
          <Field label="Purpose" htmlFor={`${prefix}-purpose`}>
            <Select id={`${prefix}-purpose`} value={purpose} onChange={(event) => setPurpose(event.target.value)}>
              <option value="">Not specified</option>
              {PURPOSE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <div className="mt-4">
          <Field label="Notes" htmlFor={`${prefix}-notes`} hint="Anything the buyer said that does not fit a field.">
            <Textarea
              id={`${prefix}-notes`}
              value={notes}
              placeholder="e.g. Wants higher floor, needs parking for two cars, flexible on possession."
              onChange={(event) => setNotes(event.target.value)}
            />
          </Field>
        </div>
      </FormSection>
    </Modal>
  );
}

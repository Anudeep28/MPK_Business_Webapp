/** Create / edit property modal with grouped fields and client-side validation. */
import { useId, useState, type InputHTMLAttributes } from "react";
import { Save, X } from "lucide-react";
import { api } from "../../../lib/api";
import { formatPriceShort, titleCase } from "../../../lib/format";
import { PROPERTY_TYPE_LABELS } from "../../../lib/format";
import type { Property, PropertyDetail, PropertyListItem, PropertyOptions } from "../../../lib/types";
import { Button, Field, FormSection, Input, Modal, Select, Textarea, useToast } from "../../ui";
import { errorMessage } from "../inbox-utils";
import {
  AREA_UNITS,
  AVAILABILITY_OPTIONS,
  FALLBACK_STATUSES,
  FALLBACK_TRANSACTION_TYPES,
  FURNISHING_OPTIONS,
  buildPropertyPayload,
  emptyPropertyForm,
  propertyToForm,
  validatePropertyForm,
  type PropertyFormErrors,
  type PropertyFormState,
} from "./property-utils";

type SelectOption = { value: string; label: string };

function TextField({
  label,
  value,
  onChange,
  error,
  hint,
  required,
  span,
  ...rest
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: string;
  required?: boolean;
  span?: boolean;
} & Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  const id = useId();
  return (
    <div className={span ? "span-2" : undefined}>
      <Field label={label} hint={hint} required={required} htmlFor={id}>
        <Input
          id={id}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={Boolean(error)}
          {...rest}
        />
        {error ? (
          <div className="xs" style={{ color: "var(--danger)" }}>
            {error}
          </div>
        ) : null}
      </Field>
    </div>
  );
}

function SelectField({
  label,
  value,
  onChange,
  options,
  error,
  required,
  placeholder,
  hint,
  span,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  error?: string;
  required?: boolean;
  placeholder?: string;
  hint?: string;
  span?: boolean;
}) {
  const id = useId();
  return (
    <div className={span ? "span-2" : undefined}>
      <Field label={label} hint={hint} required={required} htmlFor={id}>
        <Select id={id} value={value} onChange={(event) => onChange(event.target.value)} aria-invalid={Boolean(error)}>
          {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </Select>
        {error ? (
          <div className="xs" style={{ color: "var(--danger)" }}>
            {error}
          </div>
        ) : null}
      </Field>
    </div>
  );
}

function TextAreaField({
  label,
  value,
  onChange,
  rows = 3,
  placeholder,
  span = true,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  placeholder?: string;
  span?: boolean;
}) {
  const id = useId();
  return (
    <div className={span ? "span-2" : undefined}>
      <Field label={label} htmlFor={id}>
        <Textarea id={id} value={value} rows={rows} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} />
      </Field>
    </div>
  );
}

export function PropertyFormModal({
  mode,
  initial,
  options,
  optionsLoading,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  initial: PropertyDetail | PropertyListItem | null;
  options: PropertyOptions | null;
  optionsLoading: boolean;
  onClose: () => void;
  onSaved: (property: Property) => void;
}) {
  const toast = useToast();
  const cityFallback = options?.city || initial?.city || "Pune";
  const [form, setForm] = useState<PropertyFormState>(() =>
    mode === "edit" && initial ? propertyToForm(initial, cityFallback) : emptyPropertyForm(cityFallback),
  );
  const [errors, setErrors] = useState<PropertyFormErrors>({});
  const [saving, setSaving] = useState(false);
  const localityListId = useId();

  const transactionTypes = options?.transaction_types?.length ? options.transaction_types : FALLBACK_TRANSACTION_TYPES;
  const propertyTypes: SelectOption[] =
    options?.property_types?.length && options.property_types.length > 0
      ? options.property_types.map((option) => ({ value: option.value, label: option.label }))
      : Object.entries(PROPERTY_TYPE_LABELS).map(([value, label]) => ({ value, label }));
  const statuses = options?.statuses?.length ? options.statuses : FALLBACK_STATUSES;
  const localities = options?.localities ?? [];
  const amenitySuggestions = options?.amenities ?? [];
  const furnishing = options?.furnishing?.length ? options.furnishing : FURNISHING_OPTIONS;
  const availability = options?.availability?.length ? options.availability : AVAILABILITY_OPTIONS;

  const setField = <K extends keyof PropertyFormState>(key: K, value: PropertyFormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
    setErrors((previous) => {
      const clearsFallbackError = key === "title" || key === "property_type";
      if (
        !previous[key] &&
        !(key === "area_input_value" && previous.area) &&
        key !== "transaction_type" &&
        !clearsFallbackError
      ) {
        return previous;
      }
      const next = { ...previous };
      delete next[key];
      if (key === "area_input_value") delete next.area;
      if (key === "transaction_type") delete next.price_inr;
      if (clearsFallbackError) delete next.locality;
      return next;
    });
  };

  const toggleAmenity = (name: string) => {
    setForm((previous) => ({
      ...previous,
      amenities: previous.amenities.includes(name)
        ? previous.amenities.filter((item) => item !== name)
        : [...previous.amenities, name],
    }));
  };

  const parsedPrice = form.price_inr.trim() ? Number(form.price_inr) : Number.NaN;
  const priceHint =
    Number.isFinite(parsedPrice) && parsedPrice > 0
      ? `= ${formatPriceShort(parsedPrice)}`
      : "Amount in rupees, e.g. 8500000 for ₹85 L";

  const submit = async () => {
    const validation = validatePropertyForm(form);
    setErrors(validation);
    if (Object.keys(validation).length > 0) {
      toast.error("Please fix the highlighted fields before saving.");
      return;
    }
    setSaving(true);
    try {
      const payload = buildPropertyPayload(form);
      const saved =
        mode === "edit" && initial ? await api.properties.update(initial.id, payload) : await api.properties.create(payload);
      toast.success(
        mode === "edit" ? "Property updated" : `Property ${saved.code || `#${saved.id}`} created`,
      );
      onSaved(saved);
    } catch (error) {
      toast.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      wide
      onClose={onClose}
      closeOnBackdrop={!saving}
      title={mode === "edit" ? "Edit property" : "Add property"}
      sub={
        mode === "edit"
          ? `${initial?.code || `Property #${initial?.id ?? ""}`} · updates are audited`
          : "Create a listing manually — AI-extracted listings arrive through the inbox."
      }
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={saving} icon={<X size={14} />}>
            Cancel
          </Button>
          <Button variant="primary" onClick={() => void submit()} loading={saving} icon={<Save size={14} />}>
            {mode === "edit" ? "Save changes" : "Create property"}
          </Button>
        </>
      }
    >
      {optionsLoading ? <div className="hint mb-4">Loading field options…</div> : null}

      <FormSection title="Basics" description="What the listing is and how it should appear in the inventory.">
        <div className="form-grid">
          <TextField
            label="Title"
            value={form.title}
            onChange={(value) => setField("title", value)}
            error={errors.title}
            hint="Leave blank to auto-generate from configuration and locality."
            placeholder="e.g. 2 BHK flat in Kothadi"
            span
            required={false}
          />
          <SelectField
            label="Transaction"
            value={form.transaction_type}
            onChange={(value) => setField("transaction_type", value)}
            options={transactionTypes.map((value) => ({ value, label: titleCase(value) }))}
            required
          />
          <SelectField
            label="Property type"
            value={form.property_type}
            onChange={(value) => setField("property_type", value)}
            options={propertyTypes}
            error={errors.property_type}
            required
          />
          <SelectField
            label="Status"
            value={form.status}
            onChange={(value) => setField("status", value)}
            options={statuses.map((value) => ({ value, label: titleCase(value) }))}
            required
          />
        </div>
      </FormSection>

      <FormSection title="Location" description="Pune localities are normalised against the gazetteer on save.">
        <div className="form-grid">
          <TextField label="City" value={form.city} onChange={(value) => setField("city", value)} placeholder="Pune" />
          <TextField
            label="Locality"
            value={form.locality}
            onChange={(value) => setField("locality", value)}
            error={errors.locality}
            placeholder="Start typing, e.g. Kothadi"
            list={localityListId}
          />
          <datalist id={localityListId}>
            {localities.map((locality) => (
              <option key={locality} value={locality} />
            ))}
          </datalist>
          <TextField
            label="Pincode"
            value={form.pincode}
            onChange={(value) => setField("pincode", value)}
            placeholder="411001"
            inputMode="numeric"
            maxLength={10}
          />
          <TextField
            label="Address"
            value={form.address}
            onChange={(value) => setField("address", value)}
            placeholder="Society, building, wing…"
            span
          />
          <TextField
            label="Landmark"
            value={form.landmark}
            onChange={(value) => setField("landmark", value)}
            placeholder="Near…"
          />
        </div>
      </FormSection>

      <FormSection title="Size & configuration" description="Keep the original measurement — it is converted to sq ft automatically.">
        <div className="form-grid">
          <TextField
            label="Area"
            value={form.area_input_value}
            onChange={(value) => setField("area_input_value", value)}
            error={errors.area}
            placeholder="e.g. 950"
            type="number"
            min={0}
            step="any"
            inputMode="decimal"
            required
          />
          <SelectField
            label="Area unit"
            value={form.area_input_unit}
            onChange={(value) => setField("area_input_unit", value)}
            options={AREA_UNITS.map((unit) => ({ value: unit, label: unit }))}
            required
          />
          <TextField
            label="BHK"
            value={form.bhk}
            onChange={(value) => setField("bhk", value)}
            placeholder="2"
            type="number"
            min={0}
            max={20}
            step="0.5"
            inputMode="decimal"
          />
          <TextField
            label="Bathrooms"
            value={form.bathrooms}
            onChange={(value) => setField("bathrooms", value)}
            placeholder="2"
            type="number"
            min={0}
            step={1}
          />
          <TextField
            label="Floor number"
            value={form.floor_no}
            onChange={(value) => setField("floor_no", value)}
            placeholder="3"
            type="number"
            step={1}
          />
          <TextField
            label="Total floors"
            value={form.total_floors}
            onChange={(value) => setField("total_floors", value)}
            placeholder="7"
            type="number"
            min={0}
            step={1}
          />
          <SelectField
            label="Furnishing"
            value={form.furnishing}
            onChange={(value) => setField("furnishing", value)}
            options={furnishing.map((value) => ({ value, label: titleCase(value) }))}
            placeholder="Not specified"
          />
          <TextField
            label="Age (years)"
            value={form.age_years}
            onChange={(value) => setField("age_years", value)}
            placeholder="3"
            type="number"
            min={0}
            step={1}
          />
          <SelectField
            label="Availability"
            value={form.availability}
            onChange={(value) => setField("availability", value)}
            options={availability.map((value) => ({ value, label: titleCase(value) }))}
            placeholder="Not specified"
          />
        </div>
      </FormSection>

      <FormSection title="Pricing" description="All amounts are integer rupees.">
        <div className="form-grid">
          <TextField
            label={form.transaction_type === "rent" ? "Monthly rent (₹)" : "Sale price (₹)"}
            value={form.price_inr}
            onChange={(value) => setField("price_inr", value)}
            error={errors.price_inr}
            hint={priceHint}
            placeholder="8500000"
            type="number"
            min={0}
            step={1000}
            inputMode="numeric"
            required={form.transaction_type === "sale"}
          />
          <SelectField
            label="Price negotiable"
            value={form.price_negotiable}
            onChange={(value) => setField("price_negotiable", value)}
            options={[
              { value: "true", label: "Yes" },
              { value: "false", label: "No" },
            ]}
            placeholder="Not specified"
          />
          {form.transaction_type === "rent" ? (
            <>
              <TextField
                label="Deposit (₹)"
                value={form.deposit_inr}
                onChange={(value) => setField("deposit_inr", value)}
                placeholder="100000"
                type="number"
                min={0}
                step={1000}
                inputMode="numeric"
              />
              <TextField
                label="Maintenance (₹ / month)"
                value={form.maintenance_inr}
                onChange={(value) => setField("maintenance_inr", value)}
                placeholder="3500"
                type="number"
                min={0}
                step={100}
                inputMode="numeric"
              />
            </>
          ) : null}
        </div>
      </FormSection>

      <FormSection title="Legal & land" description="Optional but improves data quality and review confidence.">
        <div className="form-grid">
          <TextField label="RERA ID" value={form.rera_id} onChange={(value) => setField("rera_id", value)} placeholder="P52100012345" />
          <TextField
            label="Survey number"
            value={form.survey_number}
            onChange={(value) => setField("survey_number", value)}
            placeholder="Survey no."
          />
          <TextField label="CTS number" value={form.cts_number} onChange={(value) => setField("cts_number", value)} placeholder="CTS no." />
          <TextField
            label="Khata number"
            value={form.khata_number}
            onChange={(value) => setField("khata_number", value)}
            placeholder="Khata no."
          />
          <TextField label="Land use" value={form.land_use} onChange={(value) => setField("land_use", value)} placeholder="Residential" />
          <SelectField
            label="Title clear"
            value={form.title_clear}
            onChange={(value) => setField("title_clear", value)}
            options={[
              { value: "true", label: "Yes" },
              { value: "false", label: "No" },
            ]}
            placeholder="Not specified"
          />
          <TextAreaField
            label="Legal notes"
            value={form.legal_notes}
            onChange={(value) => setField("legal_notes", value)}
            rows={2}
            placeholder="Encumbrances, society dues, documents pending…"
          />
        </div>
      </FormSection>

      <FormSection title="Description & amenities">
        <div className="form-grid">
          <TextAreaField
            label="Description"
            value={form.description}
            onChange={(value) => setField("description", value)}
            rows={3}
            placeholder="Highlights buyers or tenants should know about."
          />
          <TextAreaField
            label="Internal notes"
            value={form.notes}
            onChange={(value) => setField("notes", value)}
            rows={2}
            placeholder="Private notes for the team."
          />
          <div className="span-2">
            <div className="label" style={{ marginBottom: 6 }}>
              Amenities
            </div>
            {amenitySuggestions.length === 0 ? (
              <div className="hint">No amenity suggestions available from the server.</div>
            ) : (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", gap: "7px 12px" }}>
                {amenitySuggestions.map((amenity) => (
                  <label key={amenity} className="checkbox-row">
                    <input
                      type="checkbox"
                      checked={form.amenities.includes(amenity)}
                      onChange={() => toggleAmenity(amenity)}
                    />
                    <span>{amenity}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
        </div>
      </FormSection>
    </Modal>
  );
}

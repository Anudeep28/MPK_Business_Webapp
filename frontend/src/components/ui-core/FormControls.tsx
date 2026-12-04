/** Generic labelled form controls reused by the Settings and Simulator screens. */
import { useEffect, useId, useState, type ReactNode } from "react";
import { Field, Input, Select, Switch, Textarea } from "../ui";

export type Option = { value: string; label: string };

export const LANGUAGE_OPTIONS: Option[] = [
  { value: "en", label: "English" },
  { value: "hi", label: "हिंदी · Hindi" },
  { value: "mr", label: "मराठी · Marathi" },
];

export function TextField({
  label,
  value,
  onChange,
  hint,
  placeholder,
  type = "text",
  required = false,
  disabled = false,
  maxLength,
  autoComplete = "off",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  placeholder?: string;
  type?: "text" | "url" | "email" | "tel" | "password";
  required?: boolean;
  disabled?: boolean;
  maxLength?: number;
  autoComplete?: string;
}) {
  const id = useId();
  return (
    <Field label={label} hint={hint} required={required} htmlFor={id}>
      <Input
        id={id}
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        required={required}
        disabled={disabled}
        maxLength={maxLength}
        autoComplete={autoComplete}
      />
    </Field>
  );
}

export function TextareaField({
  label,
  value,
  onChange,
  hint,
  placeholder,
  rows = 3,
  disabled = false,
  onKeyDown,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  placeholder?: string;
  rows?: number;
  disabled?: boolean;
  onKeyDown?: (event: React.KeyboardEvent<HTMLTextAreaElement>) => void;
}) {
  const id = useId();
  return (
    <Field label={label} hint={hint} htmlFor={id}>
      <Textarea
        id={id}
        rows={rows}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={placeholder}
        disabled={disabled}
      />
    </Field>
  );
}

/**
 * Numeric input that keeps the raw text while focused (so typing `0.` works)
 * and clamps to min/max when the owner leaves the field.
 */
export function NumberField({
  label,
  value,
  onChange,
  hint,
  min,
  max,
  integer = false,
  disabled = false,
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  hint?: string;
  min?: number;
  max?: number;
  integer?: boolean;
  disabled?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState(() => String(value));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) setText(String(value));
  }, [value, focused]);

  const clamp = (input: number): number => {
    let next = input;
    if (typeof min === "number" && next < min) next = min;
    if (typeof max === "number" && next > max) next = max;
    if (integer) next = Math.round(next);
    return next;
  };

  return (
    <Field label={label} hint={hint} htmlFor={id}>
      <Input
        id={id}
        type="text"
        inputMode={integer ? "numeric" : "decimal"}
        autoComplete="off"
        value={text}
        disabled={disabled}
        onFocus={() => setFocused(true)}
        onChange={(event) => {
          const raw = event.target.value;
          setText(raw);
          if (raw.trim() === "") return;
          const parsed = Number(raw);
          if (Number.isFinite(parsed)) onChange(parsed);
        }}
        onBlur={() => {
          const parsed = Number(text);
          const next = text.trim() === "" || !Number.isFinite(parsed) ? value : clamp(parsed);
          setFocused(false);
          if (next !== value) onChange(next);
          setText(String(next));
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
        }}
      />
    </Field>
  );
}

export function SelectField({
  label,
  value,
  options,
  onChange,
  hint,
  disabled = false,
}: {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  hint?: string;
  disabled?: boolean;
}) {
  const id = useId();
  return (
    <Field label={label} hint={hint} htmlFor={id}>
      <Select id={id} value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </Select>
    </Field>
  );
}

export function SwitchRow({
  label,
  hint,
  checked,
  onChange,
  disabled = false,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <div
      className="row-between"
      style={{
        padding: "9px 0",
        borderBottom: "1px solid color-mix(in srgb, var(--border) 55%, transparent)",
        gap: 16,
        opacity: disabled ? 0.6 : 1,
      }}
    >
      <div style={{ minWidth: 0 }}>
        <div className="small strong">{label}</div>
        {hint ? <div className="hint">{hint}</div> : null}
      </div>
      <Switch
        checked={checked}
        onChange={(next) => {
          if (!disabled) onChange(next);
        }}
      />
    </div>
  );
}

export function CheckboxGroup({
  label,
  values,
  options,
  onChange,
  hint,
}: {
  label: string;
  values: string[];
  options: Option[];
  onChange: (values: string[]) => void;
  hint?: string;
}) {
  const id = useId();
  return (
    <fieldset style={{ border: 0, margin: 0, padding: 0 }}>
      <legend className="label" style={{ marginBottom: 7 }}>
        {label}
      </legend>
      <div className="row wrap" style={{ gap: 16 }}>
        {options.map((option) => (
          <label key={option.value} className="checkbox-row">
            <input
              type="checkbox"
              checked={values.includes(option.value)}
              onChange={(event) => {
                const next = event.target.checked
                  ? [...values, option.value]
                  : values.filter((item) => item !== option.value);
                onChange(next);
              }}
            />
            {option.label}
          </label>
        ))}
      </div>
      {hint ? (
        <div className="hint" id={`${id}-hint`} style={{ marginTop: 6 }}>
          {hint}
        </div>
      ) : null}
    </fieldset>
  );
}

/** A compact label/value tile used by the system info grid. */
export function InfoTile({ label, value, mono = false }: { label: string; value: ReactNode; mono?: boolean }) {
  return (
    <div
      style={{
        padding: "10px 12px",
        border: "1px solid var(--border)",
        borderRadius: "var(--radius-sm)",
        background: "var(--surface-2)",
        minWidth: 0,
      }}
    >
      <div className="xs muted">{label}</div>
      <div className={`small ${mono ? "mono" : ""}`} style={{ fontWeight: 600, marginTop: 3, overflowWrap: "anywhere" }}>
        {value}
      </div>
    </div>
  );
}

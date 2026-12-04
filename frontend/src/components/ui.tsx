/** Shared UI primitives. Pages should use these instead of ad-hoc markup. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  Loader2,
  Search,
  X,
  XCircle,
  type LucideIcon,
} from "lucide-react";

/* ------------------------------------------------------------------ toasts */

type ToastKind = "success" | "error" | "info";
type ToastItem = { id: number; kind: ToastKind; message: string };
type ToastApi = {
  push: (kind: ToastKind, message: string) => void;
  success: (message: string) => void;
  error: (message: string) => void;
  info: (message: string) => void;
};

const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const remove = useCallback((id: number) => {
    setItems((current) => current.filter((item) => item.id !== id));
  }, []);

  const push = useCallback(
    (kind: ToastKind, message: string) => {
      const id = Date.now() + Math.random();
      setItems((current) => [...current.slice(-3), { id, kind, message }]);
      window.setTimeout(() => remove(id), kind === "error" ? 6500 : 4200);
    },
    [remove],
  );

  const api = useMemo<ToastApi>(
    () => ({
      push,
      success: (message) => push("success", message),
      error: (message) => push("error", message),
      info: (message) => push("info", message),
    }),
    [push],
  );

  const icons = { success: CheckCircle2, error: XCircle, info: Info };

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="toast-stack" role="status" aria-live="polite">
        {items.map((item) => {
          const Icon = icons[item.kind];
          return (
            <div key={item.id} className={`toast ${item.kind}`}>
              <Icon
                size={16}
                className="toast-icon"
                color={item.kind === "success" ? "var(--success)" : item.kind === "error" ? "var(--danger)" : "var(--info)"}
              />
              <span>{item.message}</span>
              <button className="toast-close" onClick={() => remove(item.id)} aria-label="Dismiss">
                <X size={14} />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast must be used inside ToastProvider");
  return context;
}

/* ----------------------------------------------------------------- buttons */

type ButtonVariant = "primary" | "secondary" | "ghost" | "outline" | "danger" | "accent";
type ButtonSize = "sm" | "md" | "lg";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  iconOnly?: boolean;
  icon?: ReactNode;
  block?: boolean;
};

export function Button({
  variant = "secondary",
  size = "md",
  loading = false,
  iconOnly = false,
  icon,
  block = false,
  className = "",
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  const classes = [
    "btn",
    variant !== "secondary" ? `btn-${variant}` : "",
    size !== "md" ? `btn-${size}` : "",
    iconOnly ? "btn-icon" : "",
    block ? "btn-block" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button className={classes} disabled={disabled || loading} type={type} {...rest}>
      {loading ? <Loader2 size={15} className="spin" /> : icon}
      {!iconOnly && children}
    </button>
  );
}

/* ------------------------------------------------------------------- cards */

export function Card({
  children,
  className = "",
  pad = false,
  ...rest
}: { children: ReactNode; className?: string; pad?: boolean } & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={`card ${pad ? "card-pad" : ""} ${className}`} {...rest}>
      {children}
    </div>
  );
}

export function CardHeader({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="card-header">
      <div>
        <h3>{title}</h3>
        {sub ? <div className="card-sub">{sub}</div> : null}
      </div>
      {actions ? <div className="card-actions">{actions}</div> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ badges */

export function Badge({
  children,
  tone = "",
  dot = false,
  className = "",
}: {
  children: ReactNode;
  tone?: string;
  dot?: boolean;
  className?: string;
}) {
  return (
    <span className={`badge ${tone ? `badge-${tone}` : ""} ${className}`}>
      {dot ? <span className="dot" /> : null}
      {children}
    </span>
  );
}

/* ------------------------------------------------------------------ inputs */

export function Field({ label, hint, required, children, htmlFor }: { label?: string; hint?: string; required?: boolean; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="field">
      {label ? (
        <label className="label" htmlFor={htmlFor}>
          {label}
          {required ? <span className="req">*</span> : null}
        </label>
      ) : null}
      {children}
      {hint ? <div className="hint">{hint}</div> : null}
    </div>
  );
}

export function Input({ className = "", ...rest }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={`input ${className}`} {...rest} />;
}

export function Textarea({ className = "", ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className={`textarea ${className}`} {...rest} />;
}

export function Select({ className = "", children, ...rest }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select className={`select ${className}`} {...rest}>
      {children}
    </select>
  );
}

export function SearchInput({
  value,
  onChange,
  placeholder = "Search…",
  className = "",
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
}) {
  return (
    <div className={`input-group ${className}`}>
      <span className="input-icon">
        <Search size={15} />
      </span>
      <input
        className="input"
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (checked: boolean) => void; label?: string }) {
  return (
    <label className="row" style={{ cursor: "pointer", gap: 8 }}>
      <span
        role="switch"
        aria-checked={checked}
        tabIndex={0}
        className={`switch ${checked ? "on" : ""}`}
        onClick={() => onChange(!checked)}
        onKeyDown={(event) => {
          if (event.key === " " || event.key === "Enter") {
            event.preventDefault();
            onChange(!checked);
          }
        }}
      />
      {label ? <span className="small">{label}</span> : null}
    </label>
  );
}

/* ------------------------------------------------------------------- modal */

export function Modal({
  open,
  onClose,
  title,
  sub,
  children,
  footer,
  wide = false,
  closeOnBackdrop = true,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  sub?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
  closeOnBackdrop?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handler);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", handler);
      document.body.style.overflow = previous;
    };
  }, [open, onClose]);

  if (!open) return null;
  return createPortal(
    <div
      className="overlay"
      onMouseDown={(event) => {
        if (closeOnBackdrop && event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`modal ${wide ? "modal-lg" : ""}`} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Dialog"}>
        <div className="modal-header">
          <div>
            <h3>{title}</h3>
            {sub ? <div className="card-sub">{sub}</div> : null}
          </div>
          <Button variant="ghost" size="sm" iconOnly icon={<X size={16} />} onClick={onClose} aria-label="Close" style={{ marginLeft: "auto" }} />
        </div>
        <div className="modal-body">{children}</div>
        {footer ? <div className="modal-footer">{footer}</div> : null}
      </div>
    </div>,
    document.body,
  );
}

export function Drawer({
  open,
  onClose,
  title,
  sub,
  children,
  footer,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  sub?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, onClose]);
  if (!open) return null;
  return createPortal(
    <>
      <div className="drawer-overlay" onClick={onClose} />
      <aside className="drawer" aria-label={typeof title === "string" ? title : "Details"}>
        <div className="modal-header">
          <div style={{ minWidth: 0 }}>
            <h3 className="truncate">{title}</h3>
            {sub ? <div className="card-sub">{sub}</div> : null}
          </div>
          <Button variant="ghost" size="sm" iconOnly icon={<X size={16} />} onClick={onClose} aria-label="Close" style={{ marginLeft: "auto" }} />
        </div>
        <div className="modal-body" style={{ flex: 1 }}>
          {children}
        </div>
        {footer ? <div className="modal-footer">{footer}</div> : null}
      </aside>
    </>,
    document.body,
  );
}

/* -------------------------------------------------------------------- tabs */

export function Tabs<T extends string>({
  items,
  value,
  onChange,
}: {
  items: { value: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="tabs" role="tablist">
      {items.map((item) => (
        <button
          key={item.value}
          role="tab"
          aria-selected={value === item.value}
          className={`tab ${value === item.value ? "active" : ""}`}
          onClick={() => onChange(item.value)}
        >
          {item.label}
          {typeof item.count === "number" ? <span className="count">{item.count}</span> : null}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------- empty/error */

export function EmptyState({
  icon: Icon = Info,
  title,
  description,
  action,
}: {
  icon?: LucideIcon;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Icon size={22} />
      </div>
      <h4>{title}</h4>
      {description ? <p>{description}</p> : null}
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="empty">
      <div className="empty-icon" style={{ color: "var(--danger)" }}>
        <AlertTriangle size={22} />
      </div>
      <h4>Could not load this</h4>
      <p>{message}</p>
      {onRetry ? (
        <Button variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

export function LoadingBlock({ label = "Loading…", rows = 3 }: { label?: string; rows?: number }) {
  if (label) {
    return (
      <div className="loading-row">
        <span className="spinner" /> {label}
      </div>
    );
  }
  return (
    <div style={{ padding: 18 }}>
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="skeleton skeleton-line" style={{ width: `${88 - index * 12}%` }} />
      ))}
    </div>
  );
}

export function Skeleton({ height = 14, width = "100%", style }: { height?: number; width?: string | number; style?: React.CSSProperties }) {
  return <div className="skeleton" style={{ height, width, ...style }} />;
}

/* ------------------------------------------------------------------ header */

export function PageHeader({
  title,
  subtitle,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <div className="page-header">
      <div style={{ minWidth: 0 }}>
        {eyebrow ? <div className="section-title" style={{ margin: "0 0 6px" }}>{eyebrow}</div> : null}
        <h1 className="page-title">{title}</h1>
        {subtitle ? <div className="page-sub">{subtitle}</div> : null}
      </div>
      {actions ? <div className="page-header-actions">{actions}</div> : null}
    </div>
  );
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="row-between" style={{ margin: "18px 0 9px" }}>
      <div className="section-title" style={{ margin: 0 }}>
        {children}
      </div>
      {right}
    </div>
  );
}

/* ------------------------------------------------------------------ avatar */

export function Avatar({ name, size = "md", accent = false }: { name: string | null | undefined; size?: "sm" | "md" | "lg"; accent?: boolean }) {
  const initialsText = useMemo(() => {
    if (!name) return "?";
    return name
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part.charAt(0))
      .join("")
      .toUpperCase();
  }, [name]);
  return (
    <span className={`avatar ${size !== "md" ? `avatar-${size}` : ""} ${accent ? "avatar-accent" : ""}`} aria-hidden>
      {initialsText}
    </span>
  );
}

/* ------------------------------------------------------------------- score */

export function ScoreRing({ score, size = 92, label }: { score: number; size?: number; label?: string }) {
  const value = Math.max(0, Math.min(100, Math.round(score)));
  const color = value >= 80 ? "var(--success)" : value >= 60 ? "var(--warn)" : "var(--danger)";
  return (
    <div
      className="quality-ring"
      style={{
        width: size,
        height: size,
        background: `conic-gradient(${color} ${value * 3.6}deg, var(--surface-3) 0deg)`,
      }}
      aria-label={`${label || "Score"}: ${value} out of 100`}
    >
      <div
        style={{
          position: "absolute",
          inset: 8,
          borderRadius: "50%",
          background: "var(--surface)",
          display: "grid",
          placeItems: "center",
        }}
      >
        <div style={{ textAlign: "center" }}>
          <div className="val" style={{ color }}>
            {value}
          </div>
          <div className="xs muted" style={{ marginTop: -2 }}>
            /100
          </div>
        </div>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- utilities */

export function Divider({ style }: { style?: React.CSSProperties }) {
  return <hr className="divider" style={style} />;
}

export function KV({ label, value, mono = false }: { label: ReactNode; value: ReactNode; mono?: boolean }) {
  return (
    <div className="row-between" style={{ alignItems: "flex-start", gap: 16, padding: "5px 0" }}>
      <span className="small muted">{label}</span>
      <span className={`small ${mono ? "mono" : ""}`} style={{ textAlign: "right", fontWeight: 550 }}>
        {value}
      </span>
    </div>
  );
}

export function ProgressBar({ value, tone = "var(--brand)" }: { value: number; tone?: string }) {
  return (
    <div style={{ height: 6, borderRadius: 999, background: "var(--surface-3)", overflow: "hidden" }}>
      <div
        style={{
          width: `${Math.max(0, Math.min(100, value))}%`,
          height: "100%",
          background: tone,
          borderRadius: 999,
          transition: "width 300ms var(--ease)",
        }}
      />
    </div>
  );
}

/* ------------------------------------------------------------------- forms */

export function FormSection({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} style={{ marginBottom: 26 }}>
      <h3 id={id} style={{ fontSize: 14, marginBottom: 2 }}>
        {title}
      </h3>
      {description ? <div className="hint" style={{ marginBottom: 12 }}>{description}</div> : null}
      {children}
    </section>
  );
}

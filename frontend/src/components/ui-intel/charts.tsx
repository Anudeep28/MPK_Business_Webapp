/** Recharts wrappers for the data-quality trend and Ask-your-data answer charts. */
import { useMemo } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { AskChartSpec } from "./utils";

const BRAND = "#0f4d40";
const ACCENT = "#c06a24";
const INFO = "#2a5d99";
const WARN = "#92650f";
const MUTED = "#7b7465";
const GRID = "#e1dbcd";
const PIE_COLORS = [BRAND, ACCENT, INFO, WARN, "#2c7a4e", "#b03a3a", "#5b6f8a", "#8a6a45"];

const axisTick = { fill: MUTED, fontSize: 11 } as const;
const tooltipStyle = {
  background: "var(--surface)",
  border: "1px solid var(--border)",
  borderRadius: 9,
  fontSize: 12,
  color: "var(--ink)",
  boxShadow: "var(--shadow-sm)",
};

export type TrendPoint = { label: string; added?: number; issues?: number };

/** 14-day trend: listings added vs issues found. */
export function QualityTrendChart({ points }: { points: TrendPoint[] }) {
  const data = useMemo(
    () =>
      points.map((point) => ({
        label: point.label,
        added: typeof point.added === "number" ? point.added : 0,
        issues: typeof point.issues === "number" ? point.issues : 0,
      })),
    [points],
  );
  if (data.length === 0) return null;
  return (
    <>
      <div className="intel-chart-box sm">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
            <defs>
              <linearGradient id="intel-added" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={BRAND} stopOpacity={0.35} />
                <stop offset="100%" stopColor={BRAND} stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="intel-issues" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={ACCENT} stopOpacity={0.3} />
                <stop offset="100%" stopColor={ACCENT} stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke={GRID} strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="label" tick={axisTick} tickLine={false} axisLine={{ stroke: GRID }} minTickGap={16} />
            <YAxis tick={axisTick} tickLine={false} axisLine={false} width={42} allowDecimals={false} />
            <Tooltip contentStyle={tooltipStyle} />
            <Area type="monotone" dataKey="added" name="Listings added" stroke={BRAND} strokeWidth={2} fill="url(#intel-added)" isAnimationActive={false} />
            <Area type="monotone" dataKey="issues" name="Issues found" stroke={ACCENT} strokeWidth={2} fill="url(#intel-issues)" isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <div className="intel-chart-legend">
        <span>
          <span className="intel-legend-dot" style={{ background: BRAND }} />
          Listings added
        </span>
        <span>
          <span className="intel-legend-dot" style={{ background: ACCENT }} />
          Issues found
        </span>
      </div>
    </>
  );
}

function buildChartData(rows: Record<string, unknown>[], spec: AskChartSpec) {
  const labelKey = spec.labelKey;
  return rows.slice(0, 12).map((row, index) => {
    const rawLabel = labelKey ? row[labelKey] : null;
    const label = rawLabel === null || rawLabel === undefined || rawLabel === "" ? `#${index + 1}` : String(rawLabel);
    const rawValue = row[spec.valueKey];
    const value = typeof rawValue === "number" ? rawValue : Number(rawValue);
    return { label, value: Number.isFinite(value) ? value : 0 };
  });
}

const formatTick = (value: string): string => (value.length > 18 ? `${value.slice(0, 17)}…` : value);
const formatValue = (value: unknown): string =>
  typeof value === "number" ? value.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : String(value ?? "");

/** Bar / line / pie rendering for an Ask result. */
export function AskResultChart({ rows, spec }: { rows: Record<string, unknown>[]; spec: AskChartSpec }) {
  const data = useMemo(() => buildChartData(rows, spec), [rows, spec]);
  if (data.length === 0) return null;

  if (spec.kind === "pie") {
    return (
      <div className="intel-chart-box">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie data={data} dataKey="value" nameKey="label" cx="50%" cy="48%" outerRadius={92} innerRadius={46} paddingAngle={2} isAnimationActive={false}>
              {data.map((entry, index) => (
                <Cell key={entry.label} fill={PIE_COLORS[index % PIE_COLORS.length]} />
              ))}
            </Pie>
            <Tooltip contentStyle={tooltipStyle} formatter={(value) => formatValue(value)} />
            <Legend wrapperStyle={{ fontSize: 11.5, color: "var(--muted)" }} iconType="circle" iconSize={7} />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (spec.kind === "line") {
    return (
      <div className="intel-chart-box">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
            <CartesianGrid stroke={GRID} strokeDasharray="3 4" vertical={false} />
            <XAxis
              dataKey="label"
              tick={axisTick}
              tickLine={false}
              axisLine={{ stroke: GRID }}
              tickFormatter={formatTick}
              minTickGap={18}
            />
            <YAxis tick={axisTick} tickLine={false} axisLine={false} width={54} tickFormatter={(value) => formatValue(value)} />
            <Tooltip contentStyle={tooltipStyle} formatter={(value) => formatValue(value)} labelStyle={{ color: "var(--ink)" }} />
            <Line type="monotone" dataKey="value" name={spec.valueKey} stroke={BRAND} strokeWidth={2.2} dot={{ r: 3, fill: BRAND }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    );
  }

  return (
    <div className="intel-chart-box" style={{ height: Math.max(230, Math.min(430, data.length * 30 + 60)) }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 24, left: 4, bottom: 4 }}>
          <CartesianGrid stroke={GRID} strokeDasharray="3 4" horizontal={false} />
          <XAxis type="number" tick={axisTick} tickLine={false} axisLine={{ stroke: GRID }} domain={[0, "auto"]} />
          <YAxis
            type="category"
            dataKey="label"
            tick={axisTick}
            tickLine={false}
            axisLine={false}
            width={130}
            tickFormatter={formatTick}
          />
          <Tooltip contentStyle={tooltipStyle} formatter={(value) => formatValue(value)} cursor={{ fill: "var(--surface-2)", opacity: 0.5 }} />
          <Bar dataKey="value" name={spec.valueKey} fill={BRAND} radius={[0, 5, 5, 0]} barSize={16} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

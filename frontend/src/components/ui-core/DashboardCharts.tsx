/** Dashboard chart cards (recharts) with empty states and brand CSS-variable colours. */
import type { ReactNode } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChartBar, ChartPie, MapPin, MessageSquare, type LucideIcon } from "lucide-react";
import type { NamedCount, TimeSeriesPoint } from "../../lib/types";
import { titleCase } from "../../lib/format";
import { Card, CardHeader, EmptyState } from "../ui";

/** Brand-only palette; CSS variables resolve in both light and dark themes. */
const PALETTE = [
  "var(--brand)",
  "var(--brand-2)",
  "var(--accent)",
  "var(--info)",
  "var(--warn)",
  "var(--success)",
  "var(--danger)",
  "var(--muted)",
];

const TOOLTIP_STYLE = {
  background: "var(--surface)",
  border: "1px solid var(--border)",
  borderRadius: 9,
  fontSize: 12,
  color: "var(--ink)",
  boxShadow: "var(--shadow-sm)",
};

const TICK = { fontSize: 11, fill: "var(--muted)" };

function ChartCard({
  title,
  sub,
  icon: Icon,
  children,
}: {
  title: string;
  sub?: string;
  icon: LucideIcon;
  children: ReactNode;
}) {
  return (
    <Card>
      <CardHeader
        title={
          <span className="row" style={{ gap: 7 }}>
            <Icon size={15} style={{ color: "var(--muted)" }} />
            {title}
          </span>
        }
        sub={sub}
      />
      <div style={{ padding: "14px 12px 10px" }}>{children}</div>
    </Card>
  );
}

function ChartEmpty({ title, description, icon }: { title: string; description: string; icon: LucideIcon }) {
  return (
    <div style={{ minHeight: 200, display: "grid", placeItems: "center" }}>
      <EmptyState icon={icon} title={title} description={description} />
    </div>
  );
}

export function ListingsChart({ data }: { data: TimeSeriesPoint[] }) {
  return (
    <ChartCard title="Listings added" sub="Last 7 days" icon={ChartBar}>
      {data.length === 0 ? (
        <ChartEmpty
          icon={ChartBar}
          title="No listings in this window"
          description="Listings created from WhatsApp, calls or imports appear here."
        />
      ) : (
        <div role="img" aria-label="Area chart of listings added over the last 7 days">
          <ResponsiveContainer width="100%" height={200}>
            <AreaChart data={data} margin={{ top: 8, right: 10, left: -18, bottom: 0 }}>
              <defs>
                <linearGradient id="dash-listings-fill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--brand)" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="var(--brand)" stopOpacity={0.03} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="label" tickLine={false} axisLine={false} tick={TICK} interval="preserveStartEnd" />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={TICK} width={34} />
              <Tooltip contentStyle={TOOLTIP_STYLE} labelStyle={{ color: "var(--ink-2)" }} />
              <Area
                type="monotone"
                dataKey="value"
                name="Listings"
                stroke="var(--brand)"
                strokeWidth={2}
                fill="url(#dash-listings-fill)"
                dot={{ r: 2.5, fill: "var(--brand)", strokeWidth: 0 }}
                activeDot={{ r: 4 }}
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

export function MessagesChart({ data }: { data: TimeSeriesPoint[] }) {
  return (
    <ChartCard title="Messages" sub="Last 7 days" icon={MessageSquare}>
      {data.length === 0 ? (
        <ChartEmpty
          icon={MessageSquare}
          title="No messages in this window"
          description="Inbound WhatsApp messages and simulated chats show up here."
        />
      ) : (
        <div role="img" aria-label="Bar chart of messages received over the last 7 days">
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={data} margin={{ top: 8, right: 10, left: -18, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="label" tickLine={false} axisLine={false} tick={TICK} interval="preserveStartEnd" />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={TICK} width={34} />
              <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--surface-2)" }} />
              <Bar dataKey="value" name="Messages" fill="var(--brand-2)" radius={[4, 4, 0, 0]} maxBarSize={26} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

export function StatusDonut({ data }: { data: NamedCount[] }) {
  const rows = data.filter((item) => item.count > 0);
  const total = rows.reduce((sum, item) => sum + item.count, 0);
  return (
    <ChartCard title="Properties by status" sub={`${total} listing${total === 1 ? "" : "s"}`} icon={ChartPie}>
      {rows.length === 0 ? (
        <ChartEmpty
          icon={ChartPie}
          title="No properties yet"
          description="Statuses (active, under review, sold…) will be charted here."
        />
      ) : (
        <div className="row" style={{ gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <div
            role="img"
            aria-label="Donut chart of properties grouped by status"
            style={{ width: 172, height: 186, flex: "none", margin: "0 auto" }}
          >
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={rows}
                  dataKey="count"
                  nameKey="name"
                  innerRadius={52}
                  outerRadius={76}
                  paddingAngle={2}
                  stroke="var(--surface)"
                  strokeWidth={2}
                  isAnimationActive={false}
                >
                  {rows.map((entry, index) => (
                    <Cell key={`${entry.name}-${index}`} fill={PALETTE[index % PALETTE.length]} />
                  ))}
                </Pie>
                <Tooltip contentStyle={TOOLTIP_STYLE} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div style={{ flex: 1, minWidth: 150, display: "grid", gap: 5 }}>
            {rows.map((entry, index) => (
              <div className="row-between" key={`${entry.name}-${index}`} style={{ gap: 8 }}>
                <span className="row small" style={{ gap: 7, minWidth: 0 }}>
                  <span
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: 999,
                      background: PALETTE[index % PALETTE.length],
                      flex: "none",
                    }}
                  />
                  <span className="truncate">{titleCase(entry.name) || "—"}</span>
                </span>
                <span className="small num strong">{entry.count}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </ChartCard>
  );
}

export function LocalityBars({ data }: { data: NamedCount[] }) {
  const rows = [...data]
    .filter((item) => item.count > 0)
    .sort((a, b) => b.count - a.count)
    .slice(0, 6);
  return (
    <ChartCard title="Top localities" sub="Listings by area" icon={MapPin}>
      {rows.length === 0 ? (
        <ChartEmpty
          icon={MapPin}
          title="No locality data yet"
          description="Once listings are normalised to Pune localities, the busiest areas appear here."
        />
      ) : (
        <div role="img" aria-label="Horizontal bar chart of the top six localities by listing count">
          <ResponsiveContainer width="100%" height={200}>
            <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 14, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
              <XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} tick={TICK} hide />
              <YAxis
                type="category"
                dataKey="name"
                width={118}
                tickLine={false}
                axisLine={false}
                tick={{ fontSize: 11, fill: "var(--ink-2)" }}
                tickFormatter={(value: string) => (value.length > 16 ? `${value.slice(0, 15)}…` : value)}
              />
              <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--surface-2)" }} />
              <Bar dataKey="count" name="Listings" fill="var(--brand)" radius={[0, 5, 5, 0]} barSize={14} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

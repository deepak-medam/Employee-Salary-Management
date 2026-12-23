// KPI tiles and charts.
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
import type { Group, Trend } from "../lib/api";
import { bandLabels, componentFields, dateLabel, integer, money, percent, ratio } from "../lib/format";
import { Empty, Panel } from "./ui";

const PALETTE = [
  "var(--accent)",
  "var(--accent-secondary)",
  "#c787b7",
  "#a4b9fa",
  "#7954aa",
  "#ce9853",
  "#4487aa",
  "#cdd1df",
];
const BAND_COLORS: Record<string, string> = {
  within: "#78aa8d",
  below: "#ddba89",
  above: "var(--danger)",
  unassigned: "#bac0d2",
  unavailable: "#e3e6ef",
};
const AXIS_TICK = { fontSize: 10, fill: "var(--muted)" };
const TOOLTIP_STYLE = { borderRadius: 10, borderColor: "var(--line)", fontSize: 12 };

/** A KPI tile: label, big value, and a footnote. */
export function Metric({
  label,
  value,
  icon,
  foot,
  tone = "blue",
}: {
  label: string;
  value: string;
  icon: ReactNode;
  foot?: ReactNode;
  tone?: "blue" | "purple";
}) {
  return (
    <Panel className="metric-card">
      <div className="metric-title">
        <span>{label}</span>
        <span className={"metric-icon " + tone}>{icon}</span>
      </div>
      <div className="metric-value" title={value}>
        {value}
      </div>
      {foot && <div className="metric-foot">{foot}</div>}
    </Panel>
  );
}

/** Headcount or total pay over the points of a trend report. Clicking a point reports its date. */
export function TrendChart({
  data,
  onPoint,
  metric = "total",
}: {
  data: Trend;
  onPoint?: (date: string) => void;
  metric?: "total" | "headcount";
}) {
  const points = data.points.map((point) => {
    const groups = point.groups;
    let value: number | null = null;
    if (metric === "headcount") value = groups.reduce((sum, g) => sum + g.headcount, 0);
    else if (groups.some((g) => g.total != null)) value = groups.reduce((sum, g) => sum + Number(g.total ?? 0), 0);
    return { date: point.as_of, value };
  });
  if (!points.some((point) => point.value !== null)) {
    return <Empty title="No historical data" text="Choose a date range with covered compensation records." />;
  }
  const format = (value: number) => (metric === "headcount" ? integer(value) : money(value, true));
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart
          data={points}
          margin={{ top: 12, right: 17, left: 10, bottom: 4 }}
          onClick={(state) => {
            const point = points[Number(state?.activeTooltipIndex)];
            if (onPoint && point) onPoint(point.date);
          }}
        >
          <defs>
            <linearGradient id="area-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity={0.28} />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="4 4" />
          <XAxis
            dataKey="date"
            tickFormatter={(date) =>
              new Date(date + "T00:00:00").toLocaleDateString("en-US", { month: "short", year: "2-digit" })
            }
            axisLine={false}
            tickLine={false}
            tick={AXIS_TICK}
            minTickGap={20}
          />
          <YAxis tickFormatter={format} axisLine={false} tickLine={false} tick={AXIS_TICK} width={65} />
          <Tooltip
            formatter={(value) => [
              value == null ? "Unavailable" : format(Number(value)),
              metric === "headcount" ? "Active employees" : "Annualized pay",
            ]}
            labelFormatter={(date) => dateLabel(String(date))}
            contentStyle={TOOLTIP_STYLE}
          />
          <Area
            type="monotone"
            dataKey="value"
            stroke="var(--accent)"
            strokeWidth={2.5}
            fill="url(#area-fill)"
            dot={false}
            activeDot={{ r: 5, stroke: "#fff", strokeWidth: 2 }}
            connectNulls={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Headcount share by group; the eighth slice onwards is combined into "Other". */
export function CountryDonut({ groups, onSelect }: { groups: Group[]; onSelect?: (key: string) => void }) {
  const sorted = groups.filter((g) => g.headcount > 0).sort((a, b) => b.headcount - a.headcount);
  const total = sorted.reduce((sum, g) => sum + g.headcount, 0);
  if (!total) return <Empty title="No active employees" text="Import your employee data to populate this chart." />;
  const slices = sorted
    .slice(0, 7)
    .map((g, i) => ({ key: g.key, label: g.label, headcount: g.headcount, color: PALETTE[i] }));
  if (sorted.length > 7) {
    const others = sorted.slice(7).reduce((sum, g) => sum + g.headcount, 0);
    slices.push({ key: "", label: "Other", headcount: others, color: PALETTE[7] });
  }
  const select = (key: string) => key && onSelect?.(key);
  return (
    <div className="donut-layout">
      <div className="donut-chart">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={slices}
              dataKey="headcount"
              nameKey="label"
              innerRadius="65%"
              outerRadius="88%"
              paddingAngle={2}
              stroke="none"
              onClick={(_, index) => select(slices[index]?.key)}
            >
              {slices.map((slice) => (
                <Cell key={slice.label} fill={slice.color} cursor={onSelect && slice.key ? "pointer" : "default"} />
              ))}
            </Pie>
            <Tooltip formatter={(value) => [integer(Number(value)), "Employees"]} contentStyle={TOOLTIP_STYLE} />
          </PieChart>
        </ResponsiveContainer>
        <div className="donut-center">
          <strong>{integer(total)}</strong>
          <small>Active employees</small>
        </div>
      </div>
      <div className="donut-legend">
        {slices.map((slice) => (
          <button key={slice.label} onClick={() => select(slice.key)} disabled={!onSelect || !slice.key}>
            <span>
              <i className="legend-dot" style={{ background: slice.color }} />
              {slice.label}
            </span>
            <strong>{percent(slice.headcount, total)}</strong>
          </button>
        ))}
      </div>
    </div>
  );
}

/** Horizontal bars of total pay per group, largest first. */
export function DepartmentBars({ groups, onSelect }: { groups: Group[]; onSelect: (key: string) => void }) {
  const ranked = groups.filter((g) => g.total != null).sort((a, b) => Number(b.total) - Number(a.total));
  if (!ranked.length) return <Empty title="No department totals" text="Try another date or adjust the filters." />;
  const max = Math.max(1, Number(ranked[0].total));
  return (
    <div className="department-bars">
      {ranked.map((group, index) => (
        <button
          key={group.key}
          type="button"
          className="department-bar"
          onClick={() => onSelect(group.key)}
          title={`${group.label} · ${money(group.total)}`}
        >
          <strong>{group.label}</strong>
          <span className="department-bar-track" aria-hidden="true">
            <span
              style={{ width: `${(100 * Number(group.total)) / max}%`, background: PALETTE[index % PALETTE.length] }}
            />
          </span>
          <span>{money(group.total, true)}</span>
        </button>
      ))}
    </div>
  );
}

type Part = { key: string; label: string; value: number; color: string };

/** A stacked bar of parts of a whole, with a legend of each part's value and share. */
function Breakdown({ parts, format }: { parts: Part[]; format: (value: number) => string }) {
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  return (
    <>
      <div className="band-stack">
        {parts.map((part) => (
          <span
            key={part.key}
            title={`${part.label}: ${format(part.value)}`}
            style={{ background: part.color, width: (part.value / total) * 100 + "%" }}
          />
        ))}
      </div>
      <div className="band-list">
        {parts.map((part) => (
          <div className="band-item" key={part.key}>
            <span>
              <i className="legend-dot" style={{ background: part.color }} />
              {part.label}
            </span>
            <strong>
              {format(part.value)} <span className="small-muted">({percent(part.value, total)})</span>
            </strong>
          </div>
        ))}
      </div>
    </>
  );
}

/** Employees by salary band position. */
export function BandBreakdown({ counts }: { counts: Record<string, number> | null | undefined }) {
  const parts = Object.entries(counts ?? {}).map(([key, value]) => ({
    key,
    label: bandLabels[key] || key,
    value,
    color: BAND_COLORS[key],
  }));
  if (!parts.some((part) => part.value)) {
    return <Empty title="No band positions" text="Add salary bands to compare compensation." />;
  }
  return <Breakdown parts={parts} format={integer} />;
}

/** Total annual CTC split into its six components. */
export function ComponentMix({ mix }: { mix: Group["component_mix"] }) {
  const parts = componentFields.map(([key, label], i) => ({
    key,
    label,
    value: Number(mix?.[key]?.total ?? 0),
    color: PALETTE[i],
  }));
  const total = parts.reduce((sum, part) => sum + part.value, 0);
  if (!total) return <Empty title="No compensation recorded" text="Import salaries to see how pay is made up." />;
  const share = (...keys: string[]) =>
    ratio(parts.filter((part) => keys.includes(part.key)).reduce((sum, part) => sum + part.value, 0) / total);
  return (
    <>
      <dl className="band-metrics">
        <div>
          <dt>Fixed pay</dt>
          <dd>
            <strong>{share("base_amount", "fixed_allowance_amount")}</strong>
            <span>Base salary and allowances</span>
          </dd>
        </div>
        <div>
          <dt>Variable and equity</dt>
          <dd>
            <strong>{share("annual_variable", "annual_equity")}</strong>
            <span>Pay that depends on performance</span>
          </dd>
        </div>
      </dl>
      <Breakdown parts={parts} format={(value) => money(value, true)} />
    </>
  );
}

/** Histogram of a group's pay distribution. */
export function DistributionChart({ group }: { group?: Group }) {
  const buckets = (group?.distribution ?? []).map((bucket) => ({
    range: money(bucket.min, true) + " – " + money(bucket.max, true),
    label: money(bucket.min, true),
    count: bucket.count,
  }));
  if (!buckets.length) {
    return <Empty title="No salary distribution" text="There are no covered salaries in this selection." />;
  }
  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={buckets} margin={{ top: 8, right: 10, left: 0, bottom: 12 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" />
          <XAxis dataKey="label" tick={AXIS_TICK} tickLine={false} axisLine={false} minTickGap={12} />
          <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} />
          <Tooltip
            labelFormatter={(_, items) => items?.[0]?.payload?.range ?? ""}
            formatter={(value) => [integer(Number(value)), "Employees"]}
          />
          <Bar dataKey="count" radius={[5, 5, 0, 0]} fill="var(--accent)" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

// Compensation analytics: band health, pay structure, pay equity and workforce change.
import { useEffect, useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowDownToLine, ArrowUpToLine, Gauge, Target } from "lucide-react";
import { api, type EmployeeRow, type Page, type Report, type Schema, type Trend } from "../lib/api";
import { useWorkspace } from "../lib/context";
import {
  bandLabels,
  dateLabel,
  integer,
  money,
  percentChange,
  ratio,
  refName,
  signedRatio,
  yearAgo,
} from "../lib/format";
import { Metric, TrendChart } from "../components/charts";
import { ExportButton, ReportFilters, apiFilters, type OrgFilters } from "../components/filters";
import { DataTable, Empty, Field, Pager, Panel, QueryView, Select, Tabs, Tag, usePage } from "../components/ui";

type Insight = Schema["Insight"];
type Measure = Insight["measure"];
type BandHealthData = Schema["BandHealth"];
type BandCell = Schema["BandCell"];
type PayStructureData = Schema["PayStructure"];
type GradeStructure = Schema["GradeStructure"];
type PayEquityData = Schema["PayEquity"];

const VIEWS = [
  ["bands", "Band health"],
  ["structure", "Pay structure"],
  ["equity", "Pay equity"],
  ["change", "Workforce change"],
] as const;
type View = (typeof VIEWS)[number][0];

const MEASURES: Record<Measure, string> = { base: "Base salary", ctc: "Full CTC" };
const DIMENSIONS: Record<string, string> = { country: "Country", department: "Department", job_title: "Job title" };
/** Groups paid this far from comparable colleagues are worth a closer look. */
const EQUITY_THRESHOLD = 0.05;
const ANALYZING = "Analyzing compensation…";

function post<T>(path: string, body: unknown, signal: AbortSignal) {
  return api<T>(path, { method: "POST", body, signal });
}

export function Analytics() {
  const { asOf, setAsOf, refs } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const view: View = VIEWS.find(([key]) => key === params.get("view"))?.[0] || "bands";
  const band = params.get("band") || "";
  // Links from the Overview page carry filters and a date in the URL.
  const [filters, setFilters] = useState<OrgFilters>({
    country: params.get("country") || "",
    department: params.get("department") || "",
    title: params.get("title") || "",
    grade: params.get("grade") || "",
    band: Object.hasOwn(bandLabels, band) ? (band as OrgFilters["band"]) : "",
  });
  // A linked date sets the report date once, then leaves the URL so the toolbar controls it.
  useEffect(() => {
    const date = params.get("date");
    if (!date) return;
    setAsOf(date);
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("date");
        return next;
      },
      { replace: true },
    );
  }, [params, setAsOf, setParams]);

  const insight: Insight = {
    as_of: asOf,
    filters: apiFilters(filters),
    measure: "base",
    expected_data_revision: refs?.data_revision,
  };
  const showView = (key: View) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.set("view", key);
      return next;
    });

  return (
    <>
      <Tabs tabs={VIEWS} value={view} onChange={showView} className="analytics-tabs" label="Analytics views" />
      {view === "change" ? (
        <ChangeView filters={filters} onFilters={setFilters} />
      ) : (
        <>
          <ReportFilters value={filters} onChange={setFilters} />
          {view === "bands" && <BandHealth request={insight} />}
          {view === "structure" && <PayStructure request={insight} />}
          {view === "equity" && <PayEquity request={insight} initialDimension={params.get("dimension")} />}
        </>
      )}
    </>
  );
}

function MeasureSelect({ value, onChange }: { value: Measure; onChange: (value: Measure) => void }) {
  return (
    <Field label="Pay measure">
      <Select value={value} onChange={(e) => onChange(e.target.value as Measure)}>
        {Object.entries(MEASURES).map(([key, label]) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </Select>
    </Field>
  );
}

// --- Band health -------------------------------------------------------------------------------

function BandHealth({ request }: { request: Insight }) {
  const [cell, setCell] = useState<BandCell | null>(null);
  const health = useQuery({
    queryKey: ["band-health", request],
    queryFn: ({ signal }) => post<BandHealthData>("/analytics/band-health", request, signal),
  });
  return (
    <QueryView query={health} label={ANALYZING}>
      {(data) =>
        data.compared ? (
          <>
            <BandSummary data={data} />
            <div className="grid-two">
              <Panel
                title="Where pay falls outside band"
                subtitle="Share of employees outside band, by grade and country. Select a cell to list them."
              >
                <Heatmap cells={data.cells} selected={cell} onSelect={setCell} />
              </Panel>
              <Panel
                title="Compa-ratio distribution"
                subtitle="Pay as a share of band midpoint; 100% is exactly at midpoint"
              >
                <CompaHistogram buckets={data.compa_distribution} />
              </Panel>
            </div>
            <BandReviewList request={request} cell={cell} onClear={() => setCell(null)} />
          </>
        ) : (
          <Panel>
            <Empty
              title="No pay to compare with bands"
              text="Add salary bands for the grades and countries in this selection."
            />
          </Panel>
        )
      }
    </QueryView>
  );
}

const outsideShare = (c: { below: number; above: number; headcount: number }) => (c.below + c.above) / c.headcount;

function BandSummary({ data }: { data: BandHealthData }) {
  const { refs } = useWorkspace();
  const worst = [...data.cells].sort((a, b) => outsideShare(b) - outsideShare(a))[0];
  const excluded = data.unassigned + data.unavailable;
  return (
    <>
      <div className="grid-four section-gap">
        <Metric
          label="Paid within band"
          value={ratio(data.within / data.compared)}
          icon={<Target size={17} />}
          foot={`${integer(data.within)} of ${integer(data.compared)} employees`}
        />
        <Metric
          label="Below band minimum"
          value={integer(data.below)}
          icon={<ArrowDownToLine size={17} />}
          tone="purple"
          foot={`${money(data.cost_to_minimum, true)} a year to reach minimum (${ratio(data.cost_to_minimum_share)} of pay)`}
        />
        <Metric
          label="Above band maximum"
          value={integer(data.above)}
          icon={<ArrowUpToLine size={17} />}
          foot={`${money(data.excess_over_maximum, true)} a year above their maximums`}
        />
        <Metric
          label="Average compa-ratio"
          value={ratio(data.average_compa_ratio)}
          icon={<Gauge size={17} />}
          tone="purple"
          foot="Pay as a share of band midpoint"
        />
      </div>
      <p className="insight-headline">
        {ratio(1 - data.within / data.compared)} of employees are paid outside their band. The widest gap is{" "}
        <strong>
          {worst.grade} in {refName(refs?.countries, worst.country)}
        </strong>
        : {ratio(outsideShare(worst))} outside ({integer(worst.below)} below, {integer(worst.above)} above).
        {excluded > 0 && ` ${integer(excluded)} employees without a band or salary are not compared.`}
      </p>
    </>
  );
}

function Heatmap({
  cells,
  selected,
  onSelect,
}: {
  cells: BandCell[];
  selected: BandCell | null;
  onSelect: (cell: BandCell) => void;
}) {
  const countries = [...new Set(cells.map((c) => c.country))].sort();
  const grades = [...new Map(cells.map((c) => [c.grade_id, c.grade])).entries()];
  return (
    <div className="heatmap" style={{ gridTemplateColumns: `minmax(90px, auto) repeat(${countries.length}, 1fr)` }}>
      <span />
      {countries.map((country) => (
        <span key={country} className="heatmap-head">
          {country}
        </span>
      ))}
      {grades.map(([gradeId, grade]) => [
        <span key={gradeId} className="heatmap-label">
          {grade}
        </span>,
        ...countries.map((country) => {
          const cell = cells.find((c) => c.grade_id === gradeId && c.country === country);
          if (!cell) {
            return (
              <span key={gradeId + country} className="heatmap-cell empty">
                —
              </span>
            );
          }
          return (
            <button
              key={gradeId + country}
              type="button"
              className="heatmap-cell"
              aria-pressed={selected?.grade_id === gradeId && selected.country === country}
              style={{ "--heat": outsideShare(cell) } as CSSProperties}
              title={`${integer(cell.below)} below · ${integer(cell.within)} within · ${integer(cell.above)} above · compa-ratio ${ratio(cell.average_compa_ratio)}`}
              onClick={() => onSelect(cell)}
            >
              {ratio(outsideShare(cell))}
            </button>
          );
        }),
      ])}
    </div>
  );
}

function CompaHistogram({ buckets }: { buckets: BandHealthData["compa_distribution"] }) {
  const max = Math.max(1, ...buckets.map((b) => b.count));
  const label = (b: (typeof buckets)[number]) =>
    b.min == null ? `< ${ratio(b.max)}` : b.max == null ? `≥ ${ratio(b.min)}` : ratio(b.min);
  return (
    <div className="histogram" role="img" aria-label="Compa-ratio distribution">
      {buckets.map((bucket) => (
        <div
          key={label(bucket)}
          className={"histogram-bar" + (bucket.min != null && Number(bucket.min) === 1 ? " midpoint" : "")}
          title={`${label(bucket)}: ${integer(bucket.count)} employees`}
        >
          <i style={{ height: `${(bucket.count / max) * 100}%` }} />
          <span>{label(bucket)}</span>
        </div>
      ))}
    </div>
  );
}

function BandReviewList({ request, cell, onClear }: { request: Insight; cell: BandCell | null; onClear: () => void }) {
  const { refs } = useWorkspace();
  const [page, setPage] = usePage(cell ? cell.grade_id + cell.country : "");
  const body = {
    time: { mode: "snapshot", as_of: request.as_of ?? undefined },
    filters: cell ? { ...request.filters, grade_ids: [cell.grade_id], countries: [cell.country] } : request.filters,
    measure: "ctc",
    group_by: "organization",
    metrics: ["headcount"],
    expected_data_revision: request.expected_data_revision,
    exceptions_only: true,
    sort_by: "band_gap",
    page,
    page_size: 25,
  };
  const list = useQuery({
    queryKey: ["band-review", body],
    queryFn: ({ signal }) => post<Page<EmployeeRow>>("/analytics/employees", body, signal),
  });
  const scope = cell ? `${cell.grade} in ${refName(refs?.countries, cell.country)}` : "All grades and countries";
  return (
    <Panel
      title="Employees furthest from their band"
      subtitle={`${scope} · Largest gap to band minimum or maximum first`}
      action={
        cell && (
          <button className="text-button" onClick={onClear}>
            Show everyone
          </button>
        )
      }
    >
      <QueryView query={list} label={ANALYZING}>
        {(data) => (
          <>
            <DataTable
              rows={data.items}
              columns={[
                {
                  id: "employee",
                  label: "Employee",
                  cell: (row) => (
                    <Link to={"/employees/" + row.id} className="text-button">
                      {row.full_name}
                    </Link>
                  ),
                },
                { id: "grade", label: "Grade", cell: (row) => refName(refs?.job_grades, row.grade_id) },
                { id: "country", label: "Country", cell: (row) => row.country },
                {
                  id: "pay",
                  label: "Pay compared",
                  className: "amount",
                  cell: (row) => (row.band_range ? money(row.annualized[row.band_range.comparison_basis]) : "—"),
                },
                {
                  id: "range",
                  label: "Band range",
                  cell: (row) =>
                    row.band_range ? `${money(row.band_range.minimum)} – ${money(row.band_range.maximum)}` : "—",
                },
                {
                  id: "position",
                  label: "Position",
                  cell: (row) => <Tag value={row.band_position}>{bandLabels[row.band_position]}</Tag>,
                },
                { id: "gap", label: "Gap to band", className: "amount", cell: (row) => money(row.band_gap) },
              ]}
              emptyTitle="Everyone here is paid within band"
            />
            {data.total > data.page_size && <Pager data={data} onPage={setPage} />}
          </>
        )}
      </QueryView>
    </Panel>
  );
}

// --- Pay structure -----------------------------------------------------------------------------

function PayStructure({ request }: { request: Insight }) {
  const { refs } = useWorkspace();
  const [selection, setSelection] = useState<{ report: string; country: string }>();
  const [measure, setMeasure] = useState<Measure>("base");
  const report = JSON.stringify(request);
  const country = selection?.report === report ? selection.country : null;
  const body = { ...request, measure, country };
  const structure = useQuery({
    queryKey: ["pay-structure", body],
    queryFn: ({ signal }) => post<PayStructureData>("/analytics/pay-structure", body, signal),
  });
  return (
    <>
      <div className="analytics-controls">
        <Field label="Country">
          <Select
            aria-label="Pay structure country"
            value={structure.data?.country ?? country ?? ""}
            onChange={(e) => setSelection({ report, country: e.target.value })}
          >
            {(structure.data?.countries ?? []).map((code) => (
              <option key={code} value={code}>
                {refName(refs?.countries, code)}
              </option>
            ))}
          </Select>
        </Field>
        <MeasureSelect value={measure} onChange={setMeasure} />
      </div>
      <QueryView query={structure} label={ANALYZING}>
        {(data) => <StructureDetail data={data} />}
      </QueryView>
    </>
  );
}

/** How wide actual pay is (90th ÷ 10th percentile) and how wide the band is (maximum ÷ minimum). */
const paySpread = (g: GradeStructure) => Number(g.p90) / Number(g.p10);
const bandSpread = (g: GradeStructure) => (g.band ? Number(g.band.maximum) / Number(g.band.minimum) : 1);

function StructureDetail({ data }: { data: PayStructureData }) {
  const scale = Math.max(1, ...data.grades.flatMap((g) => [Number(g.p90), Number(g.band?.maximum ?? 0)])) * 1.04;
  const at = (value: string | number) => `${(Number(value) / scale) * 100}%`;
  const span = (from: string | number, to: string | number) => ({
    left: at(from),
    width: `calc(${at(to)} - ${at(from)})`,
  });
  const widest = data.grades
    .filter((g) => g.band)
    .sort((a, b) => paySpread(b) / bandSpread(b) - paySpread(a) / bandSpread(a))[0];
  const overlaps = data.grades.filter((g) => g.overlaps_next).length;
  const inverted = data.grades.filter((g) => g.step_up != null && Number(g.step_up) < 0);
  const steps = data.grades.filter((g) => Number(g.step_up) > 0).map((g) => Number(g.step_up));

  return (
    <>
      <p className="insight-headline">
        {inverted.length > 0 && (
          <>
            <strong>{inverted.map((g) => g.grade).join(", ")}</strong> {inverted.length === 1 ? "pays" : "pay"} a lower
            median than the level below. Check the grade levels in Settings, or the pay of these grades.{" "}
          </>
        )}
        {steps.length > 0 && (
          <>
            Grades with a positive step pay a median of <strong>{ratio(Math.min(...steps))}</strong> to{" "}
            <strong>{ratio(Math.max(...steps))}</strong> more than the level below,{" "}
            {overlaps
              ? `and ${overlaps} grade${overlaps === 1 ? " overlaps" : "s overlap"} the next level. `
              : "with no overlap between levels. "}
          </>
        )}
        {widest &&
          (paySpread(widest) > bandSpread(widest) ? (
            <>
              Actual pay is wider than the bands: in <strong>{widest.grade}</strong> the middle 80% spans{" "}
              {paySpread(widest).toFixed(2)}× while the band spans {bandSpread(widest).toFixed(2)}×.
            </>
          ) : (
            "Actual pay fits within the band widths."
          ))}
      </p>
      <Panel
        className="section-gap"
        title={`Pay range by grade · ${MEASURES[data.measure as Measure]}`}
        subtitle="Bars show the 10th–90th and 25th–75th percentiles of actual pay, the median, and the salary band behind them"
      >
        <div className="structure-legend">
          <span>
            <i className="legend-band" /> Salary band
          </span>
          <span>
            <i className="legend-whisker" /> 10th–90th percentile
          </span>
          <span>
            <i className="legend-box" /> Middle 50%
          </span>
          <span>
            <i className="legend-median" /> Median
          </span>
        </div>
        <div className="structure-rows">
          {data.grades.map((grade) => (
            <div className="structure-row" key={grade.grade_id}>
              <span className="structure-label">
                {grade.grade}
                <small>{integer(grade.headcount)} employees</small>
              </span>
              <span className="structure-track" aria-hidden="true">
                {grade.band && (
                  <>
                    <span className="band" style={span(grade.band.minimum, grade.band.maximum)} />
                    <span className="midpoint" style={{ left: at(grade.band.midpoint) }} />
                  </>
                )}
                <span className="whisker" style={span(grade.p10, grade.p90)} />
                <span className="box" style={span(grade.p25, grade.p75)} />
                <span className="median" style={{ left: at(grade.median) }} />
              </span>
              <strong className="structure-value">{money(grade.median, true)}</strong>
            </div>
          ))}
        </div>
      </Panel>
      <Panel title="Grade details">
        <DataTable
          rows={data.grades}
          columns={[
            { id: "grade", label: "Grade", cell: (g) => g.grade },
            { id: "headcount", label: "Employees", className: "amount", cell: (g) => integer(g.headcount) },
            { id: "median", label: "Median", className: "amount", cell: (g) => money(g.median) },
            { id: "range", label: "Middle 80%", cell: (g) => `${money(g.p10, true)} – ${money(g.p90, true)}` },
            {
              id: "band",
              label: "Band",
              cell: (g) => (g.band ? `${money(g.band.minimum, true)} – ${money(g.band.maximum, true)}` : "No band"),
            },
            {
              id: "step",
              label: "Step up from level below",
              className: "amount",
              cell: (g) =>
                Number(g.step_up) < 0 ? <Tag value="above">Inverted {ratio(g.step_up)}</Tag> : ratio(g.step_up),
            },
            { id: "spread", label: "Pay spread", className: "amount", cell: (g) => `${paySpread(g).toFixed(2)}×` },
            {
              id: "overlap",
              label: "Overlaps next level",
              cell: (g) => (g.overlaps_next ? <Tag value="below">Yes</Tag> : "No"),
            },
            {
              id: "at-risk",
              label: "Variable + equity",
              className: "amount",
              cell: (g) => ratio(Number(g.mix.annual_variable ?? 0) + Number(g.mix.annual_equity ?? 0)),
            },
          ]}
        />
      </Panel>
    </>
  );
}

// --- Pay equity --------------------------------------------------------------------------------

function PayEquity({ request, initialDimension }: { request: Insight; initialDimension: string | null }) {
  const [dimension, setDimension] = useState(initialDimension || "department");
  const [measure, setMeasure] = useState<Measure>("base");
  const body = { ...request, measure, dimension };
  const equity = useQuery({
    queryKey: ["pay-equity", body],
    queryFn: ({ signal }) => post<PayEquityData>("/analytics/pay-equity", body, signal),
  });
  return (
    <>
      <div className="analytics-controls">
        <Field label="Compare by">
          <Select value={dimension} onChange={(e) => setDimension(e.target.value)}>
            {(equity.data?.dimensions ?? Object.keys(DIMENSIONS)).map((key) => (
              <option key={key} value={key}>
                {DIMENSIONS[key] ?? key}
              </option>
            ))}
          </Select>
        </Field>
        <MeasureSelect value={measure} onChange={setMeasure} />
      </div>
      <QueryView query={equity} label={ANALYZING}>
        {(data) =>
          data.groups.length ? (
            <EquityDetail data={data} />
          ) : (
            <Panel>
              <Empty
                title="No pay to compare"
                text="No employees in this selection have a salary to compare with their peers. Try wider filters."
              />
            </Panel>
          )
        }
      </QueryView>
    </>
  );
}

function EquityDetail({ data }: { data: PayEquityData }) {
  const flagged = data.groups.filter((g) => Math.abs(Number(g.index)) >= EQUITY_THRESHOLD);
  const largest = Math.max(...data.groups.map((g) => Math.abs(Number(g.index))));
  const scale = Math.max(
    EQUITY_THRESHOLD * 2,
    ...data.groups.flatMap((g) => [Math.abs(Number(g.p25)), Math.abs(Number(g.p75))]),
  );
  const at = (value: string | number) => `${50 + (Number(value) / scale) * 50}%`;
  const peers = data.dimension === "country" ? "the same grade" : "the same grade and country";
  const name = (DIMENSIONS[data.dimension] ?? data.dimension).toLowerCase();

  return (
    <>
      <p className="insight-headline">
        {flagged.length ? (
          <>
            <strong>{flagged.length}</strong> {name} group{flagged.length === 1 ? " is" : "s are"} paid more than{" "}
            {ratio(EQUITY_THRESHOLD)} away from colleagues at {peers}:{" "}
            {flagged.map((g) => `${g.label} (${signedRatio(g.index)})`).join(", ")}.
          </>
        ) : (
          <>
            Pay is consistent: every {name} is within <strong>{signedRatio(largest).replace("+", "±")}</strong> of
            colleagues at {peers}.
          </>
        )}
      </p>
      <div className="grid-two">
        <Panel
          title={`Pay compared with peers, by ${name}`}
          subtitle={`Median pay relative to colleagues at ${peers}; the line shows the middle 50%`}
        >
          <div className="equity-rows">
            {data.groups.map((group) => {
              const index = Number(group.index);
              return (
                <div
                  className="equity-row"
                  key={group.key}
                  title={`Middle 50%: ${signedRatio(group.p25)} to ${signedRatio(group.p75)}`}
                >
                  <span className="equity-label">
                    {group.label}
                    <small>{integer(group.headcount)}</small>
                  </span>
                  <span className="equity-track" aria-hidden="true">
                    <span
                      className="whisker"
                      style={{ left: at(group.p25), width: `calc(${at(group.p75)} - ${at(group.p25)})` }}
                    />
                    <span
                      className={"bar" + (Math.abs(index) >= EQUITY_THRESHOLD ? " flagged" : "")}
                      style={
                        index < 0
                          ? { right: "50%", width: `calc(50% - ${at(index)})` }
                          : { left: "50%", width: `calc(${at(index)} - 50%)` }
                      }
                    />
                  </span>
                  <strong className="equity-value">{signedRatio(group.index)}</strong>
                </div>
              );
            })}
          </div>
        </Panel>
        <Panel
          title="Widest pay ranges for the same role"
          subtitle="Grade and country combinations where pay varies most (90th ÷ 10th percentile)"
        >
          <DataTable
            rows={data.widest_spreads}
            columns={[
              { id: "grade", label: "Grade", cell: (c) => c.grade },
              { id: "country", label: "Country", cell: (c) => c.country },
              { id: "headcount", label: "Employees", className: "amount", cell: (c) => integer(c.headcount) },
              {
                id: "range",
                label: "10th – 90th percentile",
                cell: (c) => `${money(c.p10, true)} – ${money(c.p90, true)}`,
              },
              {
                id: "spread",
                label: "Spread",
                className: "amount",
                cell: (c) => (c.spread == null ? "—" : `${Number(c.spread).toFixed(2)}×`),
              },
            ]}
          />
        </Panel>
      </div>
    </>
  );
}

// --- Workforce change --------------------------------------------------------------------------

const DRIVERS = [
  ["entered", "Entered the selection"],
  ["left", "Left the selection"],
  ["continuing_pay", "Pay changed for continuing employees"],
  ["coverage", "Pay data became available or unavailable"],
] as const;

function ChangeView({ filters, onFilters }: { filters: OrgFilters; onFilters: (filters: OrgFilters) => void }) {
  const { asOf, refs } = useWorkspace();
  const [from, setFrom] = useState(yearAgo(asOf));
  const [interval, setInterval] = useState<"month" | "year">("month");
  const [metric, setMetric] = useState<"headcount" | "total">("headcount");
  const validPeriod = Boolean(from && from <= asOf);
  const request: Report = {
    time: { mode: "trend", from, to: asOf, interval },
    filters: apiFilters(filters),
    measure: "ctc",
    group_by: "organization",
    metrics: ["headcount", "total"],
    expected_data_revision: refs?.data_revision,
  };
  const trend = useQuery({
    queryKey: ["analytics-trend", request],
    queryFn: ({ signal }) => post<Trend>("/analytics/query", request, signal),
    enabled: validPeriod,
  });
  const changeRequest = {
    from,
    as_of: asOf,
    filters: request.filters,
    expected_data_revision: request.expected_data_revision,
  };
  const change = useQuery({
    queryKey: ["analytics-workforce-change", changeRequest],
    queryFn: ({ signal }) => post<Schema["WorkforceChange"]>("/analytics/workforce-change", changeRequest, signal),
    enabled: validPeriod,
  });

  return (
    <>
      <ReportFilters
        value={filters}
        onChange={onFilters}
        actions={validPeriod && <ExportButton request={request} label="Export trend" />}
      />
      <div className="analytics-controls">
        <Field label="Compare from">
          <input type="date" value={from} max={asOf} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="Trend interval">
          <Select value={interval} onChange={(e) => setInterval(e.target.value as typeof interval)}>
            <option value="month">Monthly</option>
            <option value="year">Yearly</option>
          </Select>
        </Field>
      </div>
      {!validPeriod ? (
        <Empty title="Choose a comparison date" text="Use a date on or before the report’s as-of date." />
      ) : (
        <>
          <QueryView query={change} label="Comparing the two snapshots…">
            {(data) => <ChangeDrivers change={data} />}
          </QueryView>
          <Panel
            title="Workforce trend"
            subtitle="Period-end snapshots for the selected employees"
            action={
              <Select
                aria-label="Trend metric"
                value={metric}
                onChange={(e) => setMetric(e.target.value as typeof metric)}
              >
                <option value="headcount">Active employees</option>
                <option value="total">Covered annual CTC</option>
              </Select>
            }
          >
            <QueryView query={trend}>{(data) => <TrendChart data={data} metric={metric} />}</QueryView>
          </Panel>
        </>
      )}
    </>
  );
}

function ChangeDrivers({ change }: { change: Schema["WorkforceChange"] }) {
  const { before, after } = change;
  const rows = DRIVERS.map(([key, label]) => ({ key, label, ...change.drivers[key] }));
  const max = Math.max(1, ...rows.map((row) => Math.abs(Number(row.change_inr))));
  const covered = before.covered_headcount > 0 || after.covered_headcount > 0;
  const signedMoney = (amount: string | number) => (covered ? (Number(amount) > 0 ? "+" : "") + money(amount) : "—");
  return (
    <Panel
      title="What drove the CTC change?"
      subtitle={`${dateLabel(before.as_of)} to ${dateLabel(after.as_of)} · Covered annual CTC`}
      className="section-gap"
    >
      {before.headcount === 0 && after.headcount === 0 ? (
        <Empty title="No employees at either date" text="Try an earlier start date or adjust the filters." />
      ) : (
        <>
          <div className="workforce-summary panel-body">
            <div>
              <span>Active employees</span>
              <strong>
                {integer(before.headcount)} → {integer(after.headcount)}
              </strong>
            </div>
            <div>
              <span>Covered annual CTC</span>
              <strong>
                {money(before.total_ctc, true)} → {money(after.total_ctc, true)}
              </strong>
            </div>
            <div>
              <span>Net CTC change</span>
              <strong>{signedMoney(change.net_change_inr)}</strong>
              <span>{percentChange(after.total_ctc, before.total_ctc) ?? ""}</span>
            </div>
          </div>
          <DataTable
            rows={rows}
            columns={[
              { id: "driver", label: "Driver", cell: (row) => row.label },
              { id: "employees", label: "Employees", cell: (row) => integer(row.employees) },
              {
                id: "change",
                label: "Annual CTC impact",
                className: "amount",
                cell: (row) => signedMoney(row.change_inr),
              },
              {
                id: "scale",
                label: "Relative impact",
                cell: (row) => {
                  const amount = Number(row.change_inr);
                  return (
                    <div className="change-track" aria-hidden="true">
                      <span
                        style={{
                          width: `${(Math.abs(amount) / max) * 50}%`,
                          background: amount < 0 ? "var(--accent-secondary)" : "var(--accent)",
                          ...(amount < 0 ? { right: "50%" } : { left: "50%" }),
                        }}
                      />
                    </div>
                  );
                },
              },
            ]}
          />
          <p className="analytics-note">
            Entering or leaving a filtered group can reflect a transfer or a change in band position. Pay data coverage
            was {integer(before.covered_headcount)} of {integer(before.headcount)} at the start and{" "}
            {integer(after.covered_headcount)} of {integer(after.headcount)} at the end.
          </p>
        </>
      )}
    </Panel>
  );
}

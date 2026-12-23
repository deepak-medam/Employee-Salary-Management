import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  ChartNoAxesColumnIncreasing,
  ChartNoAxesCombined,
  FileUp,
  Info,
  Users,
  Wallet,
} from "lucide-react";
import { api, type Report, type Schema, type Snapshot, type Trend } from "../lib/api";
import { useWorkspace } from "../lib/context";
import { dateLabel, integer, money, monthsAgo, percent, percentChange, yearAgo } from "../lib/format";
import {
  BandBreakdown,
  ComponentMix,
  CountryDonut,
  DepartmentBars,
  DistributionChart,
  Metric,
  TrendChart,
} from "../components/charts";
import { ExportButton, ReportFilters, apiFilters, emptyFilters } from "../components/filters";
import { Btn, DataTable, ErrorBox, Loading, Panel, QueryView, Tag } from "../components/ui";

function report<T extends Snapshot | Trend>(request: Report, signal: AbortSignal) {
  return api<T>("/analytics/query", { method: "POST", body: request, signal });
}

export function Overview() {
  const { asOf, refs } = useWorkspace();
  const navigate = useNavigate();
  const [filters, setFilters] = useState(emptyFilters);

  const request: Report = {
    time: { mode: "snapshot", as_of: asOf },
    filters: apiFilters(filters),
    measure: "ctc",
    group_by: "organization",
    metrics: ["headcount", "total", "mean", "median", "band_counts", "compa_ratio", "distribution"],
    expected_data_revision: refs?.data_revision,
  };
  const useSnapshot = (name: string, changes: Partial<Report>) =>
    useQuery({
      queryKey: ["overview", name, request],
      queryFn: ({ signal }) => report<Snapshot>({ ...request, ...changes }, signal),
    });
  const organization = useSnapshot("organization", {});
  const lastYear = useSnapshot("last-year", { time: { mode: "snapshot", as_of: yearAgo(asOf) }, metrics: ["total"] });
  const countries = useSnapshot("countries", { group_by: "country", metrics: ["headcount"] });
  const departments = useSnapshot("departments", { group_by: "department", metrics: ["total"] });
  const components = useSnapshot("components", { metrics: ["component_mix"] });
  const trend = useQuery({
    queryKey: ["overview", "trend", request],
    queryFn: ({ signal }) =>
      report<Trend>(
        {
          ...request,
          time: { mode: "trend", from: monthsAgo(asOf, 11), to: asOf, interval: "month" },
          metrics: ["total"],
        },
        signal,
      ),
  });
  const recentChanges = useQuery({
    queryKey: ["recent-compensation"],
    queryFn: ({ signal }) => api<Schema["CompensationChange"][]>("/analytics/recent-compensation", { signal }),
  });

  const org = organization.data?.groups[0];
  const annualChange = percentChange(org?.total, lastYear.data?.groups[0]?.total);
  const banded = org?.band_counts ? percent(org.headcount - (org.band_counts.unassigned ?? 0), org.headcount) : "—";
  const openAnalytics = (view: string, extra: Record<string, string> = {}) =>
    navigate("/analytics?" + new URLSearchParams({ view, date: asOf, ...filters, ...extra }));
  const link = (text: string, onClick: () => void) => (
    <button className="text-button" onClick={onClick}>
      {text}
      <ArrowUpRight size={13} />
    </button>
  );

  return (
    <>
      <ReportFilters
        value={filters}
        onChange={setFilters}
        actions={
          <>
            <ExportButton request={request} />
            <Btn icon={<FileUp size={16} />} onClick={() => navigate("/imports")}>
              Import data
            </Btn>
          </>
        }
      />
      <ErrorBox error={organization.error} retry={() => organization.refetch()} />
      {!!org?.missing_measure && (
        <div className="notice warning coverage-banner">
          <Info size={17} />
          <div>
            <strong>Coverage notice</strong> · {integer(org.missing_measure)} employees have no salary yet. Only
            employees with a salary contribute to pay totals.
          </div>
        </div>
      )}
      {org?.headcount === 0 && (
        <div className="notice coverage-banner">
          <Info size={17} />
          No active employees for the selected date and filters.{" "}
          <button className="text-button" onClick={() => navigate("/imports")}>
            Start onboarding <ArrowUpRight size={13} />
          </button>
        </div>
      )}
      <div className="grid-four">
        <Metric
          label="Active employees"
          value={integer(org?.headcount)}
          icon={<Users size={18} />}
          foot={
            <>
              <strong>{integer(org?.covered_headcount)}</strong> with covered CTC
            </>
          }
        />
        <Metric
          label="Total annual CTC"
          value={money(org?.total, true)}
          icon={<Wallet size={18} />}
          tone="purple"
          foot={
            <>
              <strong>{annualChange ?? "—"}</strong> vs a year ago
            </>
          }
        />
        <Metric
          label="Average annual CTC"
          value={money(org?.mean, true)}
          icon={<ChartNoAxesColumnIncreasing size={18} />}
          foot={<>{org ? percent(org.covered_headcount, org.headcount) : "—"} data coverage</>}
        />
        <Metric
          label="Median annual CTC"
          value={money(org?.median, true)}
          icon={<ChartNoAxesCombined size={18} />}
          tone="purple"
          foot="50th percentile"
        />
      </div>
      <div className="grid-wide">
        <Panel
          title="Compensation trend"
          subtitle="Annualized CTC over the last 12 months"
          action={link("View analytics", () => openAnalytics("change"))}
        >
          <QueryView query={trend}>
            {(data) => <TrendChart data={data} onPoint={(date) => openAnalytics("change", { date })} />}
          </QueryView>
          <div className="chart-footer">
            <span className="chart-legend">
              <span>
                <i className="legend-dot" style={{ background: "var(--accent)" }} />
                Annual CTC
              </span>
            </span>
            <span>Period-end snapshots · INR</span>
          </div>
        </Panel>
        <Panel
          title="Employees by country"
          subtitle="Active headcount distribution"
          action={link("Explore", () => openAnalytics("equity", { dimension: "country" }))}
        >
          <QueryView query={countries}>
            {(data) => (
              <CountryDonut groups={data.groups} onSelect={(key) => openAnalytics("bands", { country: key })} />
            )}
          </QueryView>
        </Panel>
      </div>
      <div className="grid-wide">
        <Panel
          title="Compensation by department"
          subtitle="Total covered annual CTC"
          action={link("View all", () => openAnalytics("equity", { dimension: "department" }))}
        >
          <QueryView query={departments}>
            {(data) => (
              <DepartmentBars groups={data.groups} onSelect={(key) => openAnalytics("bands", { department: key })} />
            )}
          </QueryView>
        </Panel>
        <Panel
          title="Salary band overview"
          subtitle="Position within applicable salary bands"
          action={
            <div className="overview-band-links">
              {link("Manage bands", () => navigate("/salary-bands"))}
              {link("Review exceptions", () => openAnalytics("bands"))}
            </div>
          }
        >
          {organization.isPending ? (
            <Loading />
          ) : (
            <>
              <dl className="band-metrics">
                <div>
                  <dt>Salary band coverage</dt>
                  <dd>
                    <strong>{banded}</strong>
                    <span>Active employees with a band</span>
                  </dd>
                </div>
                <div>
                  <dt>Average compa-ratio</dt>
                  <dd>
                    <strong>{org?.compa_ratio == null ? "—" : percent(Number(org.compa_ratio), 1)}</strong>
                    <span>100% equals the band midpoint</span>
                  </dd>
                </div>
              </dl>
              <BandBreakdown counts={org?.band_counts} />
            </>
          )}
        </Panel>
      </div>
      <div className="grid-two">
        <Panel
          title="Salary distribution"
          subtitle="Covered annual CTC ranges"
          action={link("Explore", () => openAnalytics("structure"))}
        >
          {organization.isPending ? <Loading /> : <DistributionChart group={org} />}
        </Panel>
        <Panel
          title="CTC component mix"
          subtitle="How total annual CTC splits across pay components"
          action={link("Pay structure", () => openAnalytics("structure"))}
        >
          <QueryView query={components}>{(data) => <ComponentMix mix={data.groups[0]?.component_mix} />}</QueryView>
        </Panel>
      </div>
      <Panel
        title="Recent compensation changes"
        subtitle="Latest recorded salary revisions"
        action={link("View audit log", () => navigate("/audit?entity_type=compensation"))}
      >
        <QueryView query={recentChanges}>
          {(changes) => (
            <DataTable
              rows={changes}
              columns={[
                {
                  id: "employee",
                  label: "Employee",
                  cell: (r) => (
                    <Link to={"/employees/" + r.employee_id} className="text-button">
                      {r.full_name}
                    </Link>
                  ),
                },
                { id: "ctc", label: "Annual CTC", className: "amount", cell: (r) => money(r.annual_ctc) },
                { id: "effective", label: "Effective date", cell: (r) => dateLabel(r.effective_date) },
                { id: "time", label: "Recorded", cell: (r) => dateLabel(r.recorded_at) },
                { id: "action", label: "Action", cell: (r) => <Tag value={r.action} /> },
                { id: "reason", label: "Reason", className: "change-reason", cell: (r) => r.reason },
              ]}
              emptyTitle="No recent salary changes"
              emptyText="New compensation revisions will appear here."
            />
          )}
        </QueryView>
      </Panel>
    </>
  );
}

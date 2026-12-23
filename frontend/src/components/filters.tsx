// The report filter bar shared by Overview, Employees and Analytics, plus the report export button.
import { useState, type ReactNode } from "react";
import { Download, RefreshCw } from "lucide-react";
import { download, type Report, type Schema } from "../lib/api";
import { useInvalidate, useWorkspace } from "../lib/context";
import { bandLabels, today } from "../lib/format";
import { Btn, ErrorBox, Field, RefSelect, Select, Toolbar, useAction } from "./ui";

export type OrgFilters = {
  country: string;
  department: string;
  title: string;
  grade: string;
  band: NonNullable<Schema["Filters"]["band_position"]> | "";
};

export const emptyFilters: OrgFilters = { country: "", department: "", title: "", grade: "", band: "" };

/** The filter bar's selections as an API ``Filters`` object. */
export function apiFilters(filters: OrgFilters) {
  return {
    search: "",
    countries: filters.country ? [filters.country] : [],
    department_ids: filters.department ? [filters.department] : [],
    job_title_ids: filters.title ? [filters.title] : [],
    grade_ids: filters.grade ? [filters.grade] : [],
    band_position: filters.band || undefined,
  };
}

/** The workspace's as-of date, which every page reports on. */
export function AsOfDate() {
  const workspace = useWorkspace();
  return (
    <input
      type="date"
      aria-label="As of date"
      max={today()}
      value={workspace.asOf}
      onChange={(e) => e.target.value && workspace.setAsOf(e.target.value)}
    />
  );
}

export function ReportFilters({
  value,
  onChange,
  children,
  actions,
  className,
}: {
  value: OrgFilters;
  onChange: (filters: OrgFilters) => void;
  children?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  const { refs } = useWorkspace();
  const refresh = useInvalidate();
  const choose = (key: keyof OrgFilters, label: string, placeholder: string, items = refs?.countries) => (
    <RefSelect
      includeArchived
      aria-label={label}
      items={items}
      value={value[key]}
      onChange={(e) => onChange({ ...value, [key]: e.target.value })}
      placeholder={placeholder}
    />
  );
  return (
    <Toolbar filterLabel="Report filters" actions={actions} className={className}>
      <AsOfDate />
      {choose("country", "Country", "All countries", refs?.countries)}
      {choose("department", "Department", "All departments", refs?.departments)}
      {choose("title", "Job title", "All roles", refs?.job_titles)}
      {choose("grade", "Grade", "All grades", refs?.job_grades)}
      <Select
        aria-label="Salary band position"
        value={value.band}
        onChange={(e) => onChange({ ...value, band: e.target.value as OrgFilters["band"] })}
      >
        <option value="">All bands</option>
        {Object.entries(bandLabels).map(([key, label]) => (
          <option key={key} value={key}>
            {label}
          </option>
        ))}
      </Select>
      {children}
      <button className="icon-button" title="Refresh data" aria-label="Refresh data" onClick={refresh}>
        <RefreshCw size={15} />
      </button>
    </Toolbar>
  );
}

/** Downloads a report as a summary or an employee breakdown, in Excel or CSV. */
export function ExportButton({ request, label = "Export" }: { request: Report; label?: string }) {
  const [open, setOpen] = useState(false);
  const [format, setFormat] = useState<"xlsx" | "csv">("xlsx");
  const [kind, setKind] = useState<"summary" | "employees">("summary");
  const exporting = useAction();
  async function save() {
    await download(
      "/analytics/export",
      { method: "POST", body: { ...request, format, kind } },
      "compensation-report." + format,
    );
    setOpen(false);
  }
  return (
    <div className="export-control">
      <Btn secondary icon={<Download size={15} />} onClick={() => setOpen((x) => !x)}>
        {label}
      </Btn>
      {open && (
        <div className="export-popover">
          <Field label="Export contents">
            <Select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="summary">Report summary</option>
              <option value="employees">Employee breakdown</option>
            </Select>
          </Field>
          <Field label="File format">
            <Select value={format} onChange={(e) => setFormat(e.target.value as typeof format)}>
              <option value="xlsx">Excel (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
            </Select>
          </Field>
          <ErrorBox error={exporting.error} />
          <Btn disabled={exporting.busy} onClick={() => exporting.run(save)}>
            {exporting.busy ? "Preparing…" : "Download report"}
          </Btn>
        </div>
      )}
    </div>
  );
}

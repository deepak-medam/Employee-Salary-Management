// The employee directory and the "Add employee" dialog.
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FileUp, Info, Plus, Search } from "lucide-react";
import { api, withQuery, type EmployeeRow, type Page, type Report, type Schema } from "../lib/api";
import { useInvalidate, useWorkspace } from "../lib/context";
import { bandLabels, initials, money, refName, today } from "../lib/format";
import { ExportButton, ReportFilters, apiFilters, emptyFilters } from "../components/filters";
import {
  Btn,
  DataTable,
  Field,
  FormDialog,
  Pager,
  Panel,
  QueryView,
  RefSelect,
  Select,
  SortButton,
  Tag,
  useAction,
  usePage,
} from "../components/ui";
import { PayForm, emptyPay } from "./EmployeeDetail";

type Sort = "employee_code" | "full_name" | "joining_date" | "ctc";

export function Employees() {
  const { asOf, refs } = useWorkspace();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const invalidate = useInvalidate();
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [debouncedSearch, setDebouncedSearch] = useState(search);
  const [filters, setFilters] = useState(emptyFilters);
  const [status, setStatus] = useState("active");
  const [size, setSize] = useState(25);
  const [sort, setSort] = useState<Sort>("employee_code");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  // The data revision when the create dialog opened, or null while it is closed.
  const [creating, setCreating] = useState<number | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search), 250);
    return () => clearTimeout(timer);
  }, [search]);
  const [page, setPage] = usePage(JSON.stringify([debouncedSearch, filters, status, asOf, size, sort, order]));

  const path = withQuery("/employees", {
    page,
    page_size: size,
    q: debouncedSearch,
    as_of: asOf,
    country: filters.country,
    department_id: filters.department,
    job_title_id: filters.title,
    grade_id: filters.grade,
    status: status === "all" ? ["active", "archived"] : status,
    band_position: filters.band,
    sort,
    order,
  });
  const list = useQuery({
    queryKey: ["employees", path],
    queryFn: ({ signal }) => api<Page<EmployeeRow>>(path, { signal }),
  });
  const revision = list.data?.data_revision ?? refs?.data_revision ?? 0;
  const exportRequest: Report = {
    time: { mode: "snapshot", as_of: asOf },
    filters: { ...apiFilters(filters), search: debouncedSearch },
    measure: "ctc",
    group_by: "organization",
    metrics: ["headcount", "total", "mean", "median"],
    expected_data_revision: revision,
  };
  function sortBy(key: Sort) {
    setOrder(sort === key && order === "asc" ? "desc" : "asc");
    setSort(key);
  }
  const profile = (employee: EmployeeRow) => "/employees/" + employee.id;

  return (
    <>
      <ReportFilters
        className="employee-directory-toolbar"
        value={filters}
        onChange={setFilters}
        actions={
          <>
            <ExportButton request={exportRequest} />
            <Btn secondary icon={<FileUp size={16} />} onClick={() => navigate("/imports")}>
              Bulk import
            </Btn>
            <Btn icon={<Plus size={17} />} disabled={!refs} onClick={() => setCreating(revision)}>
              Add employee
            </Btn>
          </>
        }
      >
        <Select aria-label="Employment status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="active">Active</option>
          <option value="archived">Archived</option>
          <option value="all">All statuses</option>
        </Select>
      </ReportFilters>
      <Panel>
        <div className="table-toolbar">
          <div className="search-input employee-directory-search">
            <Search size={16} aria-hidden="true" />
            <input
              data-employee-search
              placeholder="Search name or ID"
              aria-label="Search employee directory"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
        {status !== "active" && (
          <div className="notice" style={{ margin: "0 15px 12px" }}>
            <Info size={15} />
            Exports and organization analytics include known active employees only.
          </div>
        )}
        <QueryView query={list}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                onRow={(employee) => navigate(profile(employee))}
                columns={[
                  {
                    id: "name",
                    label: (
                      <SortButton active={sort === "full_name"} onClick={() => sortBy("full_name")}>
                        Employee
                      </SortButton>
                    ),
                    cell: (r) => (
                      <div className="person-cell">
                        <span className="avatar" aria-hidden="true">
                          {initials(r.full_name)}
                        </span>
                        <Link to={profile(r)} className="strong" onClick={(e) => e.stopPropagation()}>
                          {r.full_name}
                        </Link>
                      </div>
                    ),
                  },
                  { id: "department", label: "Department", cell: (r) => refName(refs?.departments, r.department_id) },
                  {
                    id: "job",
                    label: "Job title",
                    cell: (r) => (
                      <div>
                        {refName(refs?.job_titles, r.job_title_id)}
                        <div className="small-muted">{refName(refs?.job_grades, r.grade_id)}</div>
                      </div>
                    ),
                  },
                  { id: "country", label: "Country", cell: (r) => refName(refs?.countries, r.country) },
                  {
                    id: "ctc",
                    label: (
                      <SortButton active={sort === "ctc"} onClick={() => sortBy("ctc")}>
                        Annual CTC (INR)
                      </SortButton>
                    ),
                    className: "amount",
                    cell: (r) => money(r.amount_inr),
                  },
                  { id: "status", label: "Status", cell: (r) => <Tag value={r.status} /> },
                  {
                    id: "band",
                    label: "Salary band",
                    cell: (r) => (
                      <>
                        <Tag value={r.band_position}>{bandLabels[r.band_position]}</Tag>
                        {r.band_range && (
                          <div
                            className="small-muted"
                            title={`${money(r.band_range.minimum)} – ${money(r.band_range.maximum)}`}
                          >
                            {r.band_range.comparison_basis === "base" ? "Base" : "CTC"} ·{" "}
                            {money(r.band_range.minimum, true)} – {money(r.band_range.maximum, true)}
                          </div>
                        )}
                      </>
                    ),
                  },
                ]}
                emptyTitle="No employees found"
                emptyText="Change filters or import employee records."
              />
              <Pager data={data} onPage={setPage} onSize={setSize} />
            </>
          )}
        </QueryView>
      </Panel>
      {creating !== null && (
        <CreateEmployee
          revision={creating}
          onClose={() => setCreating(null)}
          onDone={(id) => {
            setCreating(null);
            invalidate();
            navigate("/employees/" + id);
          }}
        />
      )}
    </>
  );
}

function CreateEmployee({
  revision,
  onClose,
  onDone,
}: {
  revision: number;
  onClose: () => void;
  onDone: (id: string) => void;
}) {
  const { refs } = useWorkspace();
  const [withPay, setWithPay] = useState(false);
  const [pay, setPay] = useState(emptyPay);
  const saving = useAction();
  const missingReferences = !refs?.departments.length || !refs.job_titles.length || !refs.job_grades.length;

  return (
    <FormDialog
      title="Add employee"
      description="Create the identity, first assignment and active employment status."
      wide
      onClose={onClose}
      submitting={saving.busy}
      error={saving.error}
      submitText="Create employee"
      onSubmit={(event) => {
        event.preventDefault();
        const fields = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
        saving.run(async () => {
          const created = await api<Schema["EmployeeMutation"]>("/employees", {
            method: "POST",
            body: {
              ...fields,
              work_email: fields.work_email || null,
              expected_data_revision: revision,
              compensation: withPay ? pay : null,
            },
          });
          onDone(created.id);
        });
      }}
    >
      <div className="form-grid">
        <Field label="Employee ID">
          <input name="employee_code" required maxLength={100} placeholder="e.g. ACME-10001" />
        </Field>
        <Field label="Full name">
          <input name="full_name" required maxLength={200} />
        </Field>
        <Field label="Work email">
          <input name="work_email" type="email" />
        </Field>
        <Field label="Joining date">
          <input name="joining_date" required type="date" max={today()} defaultValue={today()} />
        </Field>
        <Field label="Country">
          <RefSelect name="country" items={refs?.countries} required />
        </Field>
        <Field label="Department">
          <RefSelect name="department_id" items={refs?.departments} required />
        </Field>
        <Field label="Job title">
          <RefSelect name="job_title_id" items={refs?.job_titles} required />
        </Field>
        <Field label="Grade">
          <RefSelect name="grade_id" items={refs?.job_grades} required />
        </Field>
        <Field label="Reason">
          <input name="reason" required maxLength={500} defaultValue="Initial employment record" />
        </Field>
      </div>
      <div className="divider" />
      <label className="checkbox-row">
        <input type="checkbox" checked={withPay} onChange={(e) => setWithPay(e.target.checked)} />
        Record the initial compensation package
      </label>
      {withPay && (
        <div style={{ marginTop: 15 }}>
          <PayForm value={pay} onChange={setPay} />
        </div>
      )}
      {missingReferences && (
        <div className="notice warning" style={{ marginTop: 15 }}>
          Set up departments, job titles and grades in Settings, or import a spreadsheet that names them.
        </div>
      )}
    </FormDialog>
  );
}

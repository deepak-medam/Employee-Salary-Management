// One employee: current snapshot, pay breakdown, record history, and the dialogs that change them.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Archive, ArrowLeft, Edit3, Info, Plus, RotateCcw } from "lucide-react";
import { api, withQuery, type Compensation, type EmployeeDetail as Employee, type Page, type Schema } from "../lib/api";
import { useInvalidate, usePageTitle, useWorkspace } from "../lib/context";
import { bandLabels, componentFields, dateLabel, money, pretty, ratio, refName, today } from "../lib/format";
import { AsOfDate } from "../components/filters";
import {
  Btn,
  DataTable,
  Empty,
  ErrorBox,
  Field,
  FormDialog,
  Pager,
  Panel,
  QueryView,
  RefSelect,
  Select,
  Tabs,
  Tag,
  Toolbar,
  useAction,
  usePage,
  useToast,
} from "../components/ui";

type PayFields = Schema["PayFields"];
type Assignment = Schema["Assignment"];
type Status = Schema["Status"];
type Version = Assignment | Status | Compensation;
type EditKind = "identity" | "pay" | "assignment" | "status";

const HISTORY_TABS = [
  ["compensation", "Salary versions"],
  ["assignments", "Assignments"],
  ["statuses", "Employment status"],
] as const;
type HistoryTab = (typeof HISTORY_TABS)[number][0];
const HISTORY_EDITOR: Record<HistoryTab, EditKind> = {
  compensation: "pay",
  assignments: "assignment",
  statuses: "status",
};
const VERSIONED: Partial<Record<EditKind, { path: HistoryTab; noun: string }>> = {
  pay: { path: "compensation", noun: "salary" },
  assignment: { path: "assignments", noun: "assignment" },
  status: { path: "statuses", noun: "status" },
};
const ASSIGNMENT_FIELDS = [
  ["country", "Country", "countries"],
  ["department_id", "Department", "departments"],
  ["job_title_id", "Job title", "job_titles"],
  ["grade_id", "Grade", "job_grades"],
] as const;

export const emptyPay = (): PayFields => ({
  frequency: "annual",
  base_amount: "",
  fixed_allowance_amount: "0",
  annual_variable: "0",
  annual_employer_contributions: "0",
  annual_benefits: "0",
  annual_equity: "0",
  equity_valuation_note: null,
  equity_valuation_date: null,
});

function payFields(pay: Compensation | null | undefined): PayFields {
  if (!pay) return emptyPay();
  return {
    frequency: pay.frequency as PayFields["frequency"],
    base_amount: pay.base_amount ?? "",
    fixed_allowance_amount: pay.fixed_allowance_amount ?? "",
    annual_variable: pay.annual_variable ?? "",
    annual_employer_contributions: pay.annual_employer_contributions ?? "",
    annual_benefits: pay.annual_benefits ?? "",
    annual_equity: pay.annual_equity ?? "",
    equity_valuation_note: pay.equity_valuation_note,
    equity_valuation_date: pay.equity_valuation_date,
  };
}

/** The six pay components plus equity valuation details. Base and allowances follow ``frequency``. */
export function PayForm({ value, onChange }: { value: PayFields; onChange: (value: PayFields) => void }) {
  const set = (changes: Partial<PayFields>) => onChange({ ...value, ...changes });
  return (
    <div className="form-grid">
      <Field label="Base and allowance frequency">
        <Select value={value.frequency} onChange={(e) => set({ frequency: e.target.value as PayFields["frequency"] })}>
          <option value="annual">Annual</option>
          <option value="monthly">Monthly</option>
        </Select>
      </Field>
      {componentFields.map(([key, label], i) => (
        <Field key={key} label={`${label} (${i < 2 ? value.frequency : "annual"})`}>
          <input
            required
            inputMode="decimal"
            pattern="\d+(\.\d{1,4})?"
            title="A nonnegative amount with at most four decimal places"
            value={value[key]}
            placeholder="0.00"
            onChange={(e) => set({ [key]: e.target.value })}
          />
        </Field>
      ))}
      <Field label="Equity valuation date">
        <input
          type="date"
          max={today()}
          value={value.equity_valuation_date || ""}
          onChange={(e) => set({ equity_valuation_date: e.target.value || null })}
        />
      </Field>
      <Field label="Equity valuation note">
        <input
          maxLength={500}
          value={value.equity_valuation_note || ""}
          onChange={(e) => set({ equity_valuation_note: e.target.value || null })}
        />
      </Field>
      <div className="notice wide">
        <Info size={16} />
        Enter amounts in INR. Use 0 for components that do not apply.
      </div>
    </div>
  );
}

export function EmployeeDetail() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const { asOf, refs } = useWorkspace();
  const invalidate = useInvalidate();
  const toast = useToast();
  const [tab, setTab] = useState<HistoryTab>((params.get("tab") as HistoryTab) || "compensation");
  const [page, setPage] = usePage(tab);
  const [editor, setEditor] = useState<{ kind: EditKind; correction?: Version; employee: Employee } | null>(null);

  const path = withQuery("/employees/" + id, { as_of: asOf });
  const detail = useQuery({
    queryKey: ["employee", path],
    queryFn: ({ signal }) => api<Employee>(path, { signal }),
  });
  usePageTitle(detail.data?.full_name);
  const historyPath = withQuery(`/employees/${id}/${tab}`, { page, page_size: 25 });
  const history = useQuery({
    queryKey: ["employee-history", historyPath],
    queryFn: ({ signal }) => api<Page<Version>>(historyPath, { signal }),
  });

  return (
    <QueryView query={detail}>
      {(employee) => {
        const row = employee.resolved;
        const pay = employee.compensation;
        const edit = (kind: EditKind, correction?: Version) => setEditor({ kind, correction, employee });
        const details = [
          ["Employee ID", employee.employee_code],
          ["Email", employee.work_email],
          ["Joining date", dateLabel(employee.joining_date)],
          ["Country", refName(refs?.countries, row?.country)],
          ["Department", refName(refs?.departments, row?.department_id)],
          ["Job title", refName(refs?.job_titles, row?.job_title_id)],
          ["Grade", refName(refs?.job_grades, row?.grade_id)],
          ["Employment status", pretty(row?.status)],
          ["Salary effective date", dateLabel(row?.salary_effective_date)],
          ...Object.entries(employee.custom_fields ?? {}),
        ];
        return (
          <>
            <Link className="back-link" to="/employees">
              <ArrowLeft size={16} /> All employees
            </Link>
            <Toolbar
              filterLabel="Employee snapshot"
              actions={
                <>
                  <Btn secondary icon={<Edit3 size={15} />} onClick={() => edit("identity")}>
                    Edit details
                  </Btn>
                  <Btn
                    secondary
                    icon={row?.status === "active" ? <Archive size={15} /> : <RotateCcw size={15} />}
                    onClick={() => edit("status")}
                  >
                    {row?.status === "active" ? "Archive" : "Restore / activate"}
                  </Btn>
                  <Btn icon={<Plus size={15} />} onClick={() => edit("pay")}>
                    Salary revision
                  </Btn>
                </>
              }
            >
              <AsOfDate />
              {row && <Tag value={row.status} />}
            </Toolbar>
            <div className="grid-wide">
              <Panel
                title="Employee information"
                action={
                  <Btn small secondary onClick={() => edit("assignment")}>
                    Change assignment
                  </Btn>
                }
              >
                <div className="panel-body details-grid">
                  {details.map(([label, value]) => (
                    <div className="detail-field" key={label}>
                      <small>{label}</small>
                      <strong>{value || "—"}</strong>
                    </div>
                  ))}
                </div>
              </Panel>
              <Panel title="Current annual compensation" subtitle="Amounts in INR">
                <div className="panel-body">
                  <div className="comp-total">
                    <span>Full CTC</span>
                    <strong>{money(row?.amount_inr)}</strong>
                  </div>
                  <div className="money-table">
                    <div>
                      <span>Band position</span>
                      {row ? <Tag value={row.band_position}>{bandLabels[row.band_position]}</Tag> : "—"}
                    </div>
                    <div>
                      <span>Compa-ratio</span>
                      <strong>{ratio(row?.compa_ratio, 0)}</strong>
                    </div>
                  </div>
                </div>
              </Panel>
            </div>
            <Panel
              title="Compensation breakdown"
              subtitle={pay ? "Annualized amounts in INR" : "No salary record for the selected date"}
              className="section-gap"
            >
              {pay ? (
                <div className="panel-body comp-grid">
                  {componentFields.map(([key, label]) => (
                    <div key={key} className="comp-tile">
                      <span>{label}</span>
                      <strong>{money(pay.annualized[key])}</strong>
                    </div>
                  ))}
                </div>
              ) : (
                <Empty
                  title="Compensation unavailable"
                  text="Add a salary revision or import one from a spreadsheet."
                />
              )}
            </Panel>
            <Panel title="Record history" subtitle="Effective-dated records and immutable corrections">
              <Tabs tabs={HISTORY_TABS} value={tab} onChange={setTab} />
              <QueryView query={history}>
                {(data) => (
                  <>
                    <DataTable
                      rows={data.items}
                      columns={[
                        { id: "effective", label: "Effective date", cell: (r) => dateLabel(r.effective_date) },
                        { id: "revision", label: "Version", cell: (r) => "v" + r.revision_no },
                        {
                          id: "value",
                          label: { compensation: "Annual CTC", assignments: "Assignment", statuses: "Status" }[tab],
                          cell: (r) =>
                            tab === "compensation" ? (
                              money((r as Compensation).annualized.ctc)
                            ) : tab === "assignments" ? (
                              refName(refs?.departments, (r as Assignment).department_id) +
                              " · " +
                              refName(refs?.job_titles, (r as Assignment).job_title_id)
                            ) : (
                              <Tag value={(r as Status).status} />
                            ),
                        },
                        { id: "reason", label: "Reason", cell: (r) => r.reason },
                        { id: "recorded", label: "Recorded", cell: (r) => dateLabel(r.recorded_at) },
                        {
                          id: "correct",
                          label: "",
                          cell: (r) => (
                            <button className="text-button" onClick={() => edit(HISTORY_EDITOR[tab], r)}>
                              Correct <Edit3 size={12} />
                            </button>
                          ),
                        },
                      ]}
                    />
                    <Pager data={data} onPage={setPage} />
                  </>
                )}
              </QueryView>
            </Panel>
            {editor && (
              <EmployeeEditor
                {...editor}
                onClose={() => setEditor(null)}
                onDone={() => {
                  setEditor(null);
                  invalidate();
                  toast.notify("Record saved");
                }}
              />
            )}
            {toast.element}
          </>
        );
      }}
    </QueryView>
  );
}

/** Edit identity, or record (or correct) a salary, assignment or status version. */
function EmployeeEditor({
  employee,
  kind,
  correction,
  onClose,
  onDone,
}: {
  employee: Employee;
  kind: EditKind;
  correction?: Version;
  onClose: () => void;
  onDone: () => void;
}) {
  const { refs } = useWorkspace();
  const current = employee.resolved;
  const corrected = <T,>(k: EditKind) => (kind === k && correction ? (correction as T) : undefined);
  const assignmentSource = corrected<Assignment>("assignment") ?? current;
  const [name, setName] = useState(employee.full_name);
  const [email, setEmail] = useState(employee.work_email || "");
  const [date, setDate] = useState(correction?.effective_date || today());
  const [reason, setReason] = useState("");
  const [pay, setPay] = useState(payFields(corrected<Compensation>("pay") ?? employee.compensation));
  const [assignment, setAssignment] = useState({
    country: assignmentSource?.country || "",
    department_id: assignmentSource?.department_id || "",
    job_title_id: assignmentSource?.job_title_id || "",
    grade_id: assignmentSource?.grade_id || "",
  });
  const [status, setStatus] = useState<Status["status"]>(
    corrected<Status>("status")?.status ?? (current?.status === "active" ? "archived" : "active"),
  );
  const saving = useAction();
  // Pay can change only on dates when the employee is active, whatever their status today.
  const onDate = useEmployeeOn(employee, date, kind === "pay");
  const statusOnDate = onDate.snapshot.data?.resolved?.status;
  const inactiveOnDate = kind === "pay" && !!statusOnDate && statusOnDate !== "active";
  // Only one version can take effect per date, so a change on a date that already has one corrects it.
  const versioned = VERSIONED[kind];
  const history = useQuery({
    queryKey: ["employee-history", employee.id, versioned?.path],
    queryFn: ({ signal }) =>
      api<Page<Version>>(withQuery(`/employees/${employee.id}/${versioned!.path}`, { page_size: 100 }), { signal }),
    enabled: !!versioned,
  });
  const sameDate = (versions: Version[] = []) => versions.find((v) => v.effective_date === date); // Newest first.
  const replaces = sameDate(history.data?.items) ?? correction;

  const titles: Record<EditKind, string> = {
    identity: "Edit employee details",
    pay: correction ? "Correct salary version" : "Record salary revision",
    assignment: correction ? "Correct assignment version" : "Record assignment change",
    status: correction ? "Correct employment status" : status === "archived" ? "Archive employee" : "Restore employee",
  };

  async function save() {
    const base = "/employees/" + employee.id;
    const target = versioned
      ? (sameDate((history.data ?? (await history.refetch()).data)?.items) ?? correction)
      : undefined;
    const dated = {
      expected_data_revision: employee.data_revision,
      effective_date: date,
      reason,
      operation: target ? "correction" : "revision",
      corrected_version_id: target?.id ?? null,
    };
    if (kind === "identity") {
      await api(base, {
        method: "PATCH",
        body: {
          expected_data_revision: employee.data_revision,
          full_name: name,
          work_email: email || null,
          reason,
        },
      });
    } else if (kind === "pay") {
      await api(base + "/compensation", { method: "POST", body: { ...dated, ...pay } });
    } else if (kind === "assignment") {
      await api(base + "/assignments", { method: "POST", body: { ...dated, ...assignment } });
    } else {
      await api(base + "/statuses", { method: "POST", body: { ...dated, status } });
    }
    onDone();
  }

  return (
    <FormDialog
      title={titles[kind]}
      description={
        correction
          ? "A correction creates a new version and preserves the original."
          : "Changes are audited and effective-dated where applicable."
      }
      wide={kind === "pay"}
      onClose={onClose}
      onSubmit={(event) => {
        event.preventDefault();
        saving.run(save);
      }}
      submitting={saving.busy}
      error={saving.error}
      submitText={kind !== "status" ? "Save change" : status === "archived" ? "Archive employee" : "Save status"}
      canSubmit={!inactiveOnDate}
    >
      <div className="form-grid">
        {kind === "identity" ? (
          <>
            <Field label="Full name">
              <input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Work email">
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
          </>
        ) : (
          <Field label="Effective date">
            <input
              required
              type="date"
              min={employee.joining_date || undefined}
              max={today()}
              disabled={!!correction}
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </Field>
        )}
        {kind === "pay" && <ApplicableBand on={onDate} />}
        {kind === "status" && (
          <Field label="Employment status">
            <Select value={status} onChange={(e) => setStatus(e.target.value as Status["status"])}>
              <option value="active">Active</option>
              <option value="archived">Archived</option>
            </Select>
          </Field>
        )}
        {kind === "assignment" &&
          ASSIGNMENT_FIELDS.map(([key, label, items]) => (
            <Field label={label} key={key}>
              <RefSelect
                required
                items={refs?.[items]}
                value={assignment[key]}
                onChange={(e) => setAssignment({ ...assignment, [key]: e.target.value })}
              />
            </Field>
          ))}
        <Field label="Reason for change" wide>
          <textarea required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      </div>
      {inactiveOnDate && (
        <div className="notice warning" style={{ marginTop: 15 }}>
          {employee.full_name} is not active on {dateLabel(date)}, so their pay cannot change on that date. Choose a
          date when they were active.
        </div>
      )}
      {versioned && replaces && !correction && (
        <div className="notice" style={{ marginTop: 15 }}>
          <Info size={16} />
          <span>
            There is already a {versioned.noun} change recorded for {dateLabel(date)}. Saving replaces it as a
            correction; the earlier version stays in the record history.
          </span>
        </div>
      )}
      {kind === "pay" && (
        <>
          <div className="divider" />
          <PayForm value={pay} onChange={setPay} />
        </>
      )}
      {kind === "status" && status === "archived" && (
        <div className="notice warning" style={{ marginTop: 15 }}>
          Archiving preserves all employee and salary records and excludes the employee from active reports as of the
          effective date.
        </div>
      )}
    </FormDialog>
  );
}

/** The salary band that applies to the employee on the revision's effective date. */
/** The employee as of a date (assignment, status and salary band), for checking a revision's date. */
function useEmployeeOn(employee: Employee, date: string, enabled: boolean) {
  const valid = !!date && date <= today() && (!employee.joining_date || date >= employee.joining_date);
  const path = withQuery("/employees/" + employee.id, { as_of: date });
  const snapshot = useQuery({
    queryKey: ["employee", path],
    queryFn: ({ signal }) => api<Employee>(path, { signal }),
    enabled: enabled && valid,
  });
  return { valid, snapshot };
}

function ApplicableBand({ on }: { on: ReturnType<typeof useEmployeeOn> }) {
  const { valid, snapshot } = on;
  const band = snapshot.data?.salary_band;
  return (
    <section className="revision-band" aria-label="Applicable salary band" aria-live="polite">
      <h3>Applicable salary band</h3>
      {!valid ? (
        <p>Choose a valid effective date to view the salary band.</p>
      ) : snapshot.isPending ? (
        <p>Loading salary band…</p>
      ) : snapshot.isError ? (
        <ErrorBox error={snapshot.error} retry={() => snapshot.refetch()} />
      ) : !band ? (
        <p>No active salary band matches this employee’s assignment on the selected date.</p>
      ) : (
        <>
          <p>
            {band.comparison_basis === "base" ? "Annual base salary" : "Annual CTC"} · Band effective from{" "}
            {dateLabel(band.effective_date)}
          </p>
          <dl className="revision-band-range">
            {(
              [
                ["Minimum", band.minimum],
                ["Midpoint", band.midpoint],
                ["Maximum", band.maximum],
              ] as const
            ).map(([label, amount]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{money(amount)}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </section>
  );
}

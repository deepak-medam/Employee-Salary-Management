// Organization setup: the departments, job titles, grades and countries employees are assigned to.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Archive, Briefcase, Building2, Edit3, Globe, Layers, Plus, RotateCcw, Search } from "lucide-react";
import { api, withQuery, type Reference, type Schema, type Snapshot } from "../lib/api";
import { useInvalidate, useWorkspace } from "../lib/context";
import { integer, percent, today } from "../lib/format";
import {
  Btn,
  DataTable,
  ErrorBox,
  Field,
  FormDialog,
  Panel,
  RefSelect,
  Tag,
  useAction,
  useToast,
} from "../components/ui";

const LISTS = {
  departments: {
    label: "Departments",
    noun: "department",
    groupBy: "department",
    icon: Building2,
    about: "Where employees work. Used to filter reports and compare pay across teams.",
  },
  job_titles: {
    label: "Job titles",
    noun: "job title",
    groupBy: "job_title",
    icon: Briefcase,
    about: "What employees do. A salary band can be set for a specific title within a grade.",
  },
  job_grades: {
    label: "Grades",
    noun: "grade",
    groupBy: "grade",
    icon: Layers,
    about:
      "Seniority levels, ordered by level (1 is the most junior). Salary bands are defined for each grade and country.",
  },
  countries: {
    label: "Countries",
    noun: "country",
    groupBy: "country",
    icon: Globe,
    about: "Where employees are based, by two-letter ISO code. Salary bands are set per country.",
  },
} as const;
type Kind = keyof typeof LISTS;
const KINDS = Object.keys(LISTS) as Kind[];

const keyOf = (item: Reference) => item.id || item.code;
/** A code from a name: "Customer Success" → "CUSTOMER_SUCCESS". */
const codeFrom = (name: string) =>
  name
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);

/** Today's active employees per entry of every list, keyed by list and then by id (or country code). */
function useUsage() {
  const { refs } = useWorkspace();
  const asOf = today();
  return useQuery({
    queryKey: ["settings-usage", asOf, refs?.data_revision],
    queryFn: async ({ signal }) => {
      const counts = await Promise.all(
        KINDS.map((kind) =>
          api<Snapshot>("/analytics/query", {
            method: "POST",
            body: {
              time: { mode: "snapshot", as_of: asOf },
              measure: "ctc",
              group_by: LISTS[kind].groupBy,
              metrics: ["headcount"],
            },
            signal,
          }),
        ),
      );
      return Object.fromEntries(
        KINDS.map((kind, i) => [kind, Object.fromEntries(counts[i].groups.map((g) => [g.key, g.headcount]))]),
      ) as Record<Kind, Record<string, number>>;
    },
  });
}

/** Today's active salary bands per grade id and per country code. */
function useBandCoverage() {
  const asOf = today();
  return useQuery({
    queryKey: ["band-map", asOf],
    queryFn: ({ signal }) => api<Schema["BandMap"]>(withQuery("/salary-bands", { as_of: asOf }), { signal }),
    select: (map) => {
      const coverage: Record<string, number> = {};
      for (const cell of map.cells) {
        if (!cell.version?.active) continue;
        coverage[cell.grade_id] = (coverage[cell.grade_id] ?? 0) + 1;
        coverage[cell.country] = (coverage[cell.country] ?? 0) + 1;
      }
      return coverage;
    },
  });
}

export function Settings() {
  const { refs } = useWorkspace();
  const invalidate = useInvalidate();
  const toast = useToast();
  const usage = useUsage();
  const bands = useBandCoverage();
  const [kind, setKind] = useState<Kind>("departments");
  const [search, setSearch] = useState("");
  const restoring = useAction();
  const [dialog, setDialog] = useState<{ action: "edit" | "archive"; item?: Reference; revision: number } | null>(null);
  const open = (action: "edit" | "archive", item?: Reference) =>
    setDialog({ action, item, revision: refs?.data_revision ?? 0 });
  const done = (message: string) => {
    setDialog(null);
    invalidate();
    toast.notify(message);
  };
  const restore = (item: Reference) =>
    restoring.run(async () => {
      await api(`/reference-data/${kind}/${keyOf(item)}`, {
        method: "PATCH",
        body: { expected_data_revision: refs?.data_revision ?? 0, active: true },
      });
      done(`${item.name} restored`);
    });
  const list = LISTS[kind];
  const counts = usage.data?.[kind] ?? {};
  const employees = (item: Reference) => counts[keyOf(item)] ?? 0;
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  const items = (refs?.[kind] ?? [])
    .filter((item) => `${item.name} ${item.code}`.toLowerCase().includes(search.trim().toLowerCase()))
    // Active first; grades in seniority order, other lists by size.
    .sort(
      (a, b) =>
        Number(b.active) - Number(a.active) ||
        (kind === "job_grades" ? (a.level ?? 0) - (b.level ?? 0) : employees(b) - employees(a)) ||
        a.name.localeCompare(b.name, undefined, { numeric: true }),
    );
  const showBands = kind === "job_grades" || kind === "countries";

  return (
    <>
      <div className="grid-four">
        {KINDS.map((key) => {
          const { label, icon: Icon } = LISTS[key];
          const entries = refs?.[key] ?? [];
          const active = entries.filter((item) => item.active);
          const unused = usage.data ? active.filter((item) => !usage.data[key][keyOf(item)]).length : 0;
          return (
            <button
              key={key}
              type="button"
              className="setup-card"
              aria-pressed={kind === key}
              onClick={() => {
                setKind(key);
                setSearch("");
              }}
            >
              <span className="metric-icon blue">
                <Icon size={18} />
              </span>
              <span className="setup-card-text">
                <small>{label}</small>
                <strong>{integer(active.length)}</strong>
                <span>
                  {unused ? `${unused} not in use` : "All in use"}
                  {entries.length > active.length && ` · ${entries.length - active.length} archived`}
                </span>
              </span>
            </button>
          );
        })}
      </div>
      <Panel
        title={list.label}
        subtitle={list.about}
        action={
          <>
            <div className="search-input">
              <Search size={15} aria-hidden="true" />
              <input
                placeholder={`Search ${list.label.toLowerCase()}`}
                aria-label={`Search ${list.label.toLowerCase()}`}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <Btn icon={<Plus size={16} />} onClick={() => open("edit")}>
              Add {list.noun}
            </Btn>
          </>
        }
      >
        <ErrorBox error={restoring.error} />
        <DataTable
          rows={items}
          columns={[
            {
              id: "name",
              label: "Name",
              cell: (r) => (
                <div className={r.active ? "" : "archived-row"}>
                  <strong>{r.name}</strong>
                  <div className="small-muted">
                    {r.code}
                    {r.level ? ` · Level ${r.level}` : ""}
                  </div>
                </div>
              ),
            },
            {
              id: "employees",
              label: "Active employees",
              cell: (r) =>
                usage.isPending ? (
                  "…"
                ) : employees(r) ? (
                  <div className="usage">
                    <span className="usage-track" aria-hidden="true">
                      <span style={{ width: `${(100 * employees(r)) / Math.max(1, total)}%` }} />
                    </span>
                    <span>
                      {integer(employees(r))} <span className="small-muted">({percent(employees(r), total)})</span>
                    </span>
                  </div>
                ) : (
                  <span className="small-muted">Not in use</span>
                ),
            },
            ...(showBands
              ? [
                  {
                    id: "bands",
                    label: "Salary bands",
                    cell: (r: Reference) => {
                      const count = bands.data?.[keyOf(r)] ?? 0;
                      if (bands.isPending) return "…";
                      if (count) return `${count} active band${count === 1 ? "" : "s"}`;
                      return employees(r) ? <Tag value="below">No bands</Tag> : <span className="small-muted">—</span>;
                    },
                  },
                ]
              : []),
            { id: "status", label: "Status", cell: (r) => <Tag value={r.active ? "active" : "archived"} /> },
            {
              id: "actions",
              label: "",
              cell: (r) => (
                <div className="row-actions">
                  <button className="text-button" onClick={() => open("edit", r)}>
                    Rename <Edit3 size={13} />
                  </button>
                  {r.active ? (
                    <button className="text-button" onClick={() => open("archive", r)}>
                      Archive <Archive size={13} />
                    </button>
                  ) : (
                    <button className="text-button" disabled={restoring.busy} onClick={() => restore(r)}>
                      Restore <RotateCcw size={13} />
                    </button>
                  )}
                </div>
              ),
            },
          ]}
          emptyTitle={search ? "No matches" : `No ${list.label.toLowerCase()} yet`}
          emptyText={
            search ? "Try a different name or code." : `Add a ${list.noun}, or import a spreadsheet that names them.`
          }
        />
      </Panel>
      {dialog?.action === "edit" && (
        <ReferenceEditor kind={kind} {...dialog} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.action === "archive" && dialog.item && (
        <ArchiveDialog
          kind={kind}
          item={dialog.item}
          revision={dialog.revision}
          employees={employees(dialog.item)}
          onClose={() => setDialog(null)}
          onDone={done}
        />
      )}
      {toast.element}
    </>
  );
}

/** Add an entry, or rename one. */
function ReferenceEditor({
  kind,
  item,
  revision,
  onClose,
  onDone,
}: {
  kind: Kind;
  item?: Reference;
  revision: number;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const { noun } = LISTS[kind];
  const country = kind === "countries";
  const grade = kind === "job_grades";
  const [name, setName] = useState(item?.name ?? "");
  const [level, setLevel] = useState(item?.level ? String(item.level) : "");
  const [code, setCode] = useState(item?.code ?? "");
  const [codeEdited, setCodeEdited] = useState(false);
  const saving = useAction();
  const shownCode = item || country || codeEdited ? code : codeFrom(name);

  async function save() {
    if (item) {
      await api(`/reference-data/${kind}/${keyOf(item)}`, {
        method: "PATCH",
        body: { expected_data_revision: revision, name, ...(grade && { level: Number(level) }) },
      });
    } else {
      await api(`/reference-data/${kind}`, {
        method: "POST",
        body: {
          expected_data_revision: revision,
          code: shownCode,
          name,
          ...(grade && level && { level: Number(level) }),
        },
      });
    }
    onDone(item ? `${name} saved` : `${name} added`);
  }

  return (
    <FormDialog
      title={item ? (grade ? "Edit grade" : `Rename ${noun}`) : `Add ${noun}`}
      description={
        item
          ? "The new name shows everywhere, including history. The code is permanent because imports refer to it."
          : `The code identifies this ${noun} in spreadsheet imports and cannot be changed later.`
      }
      submitText={item ? (grade ? "Save grade" : "Save name") : `Add ${noun}`}
      onClose={onClose}
      onSubmit={(event) => {
        event.preventDefault();
        saving.run(save);
      }}
      submitting={saving.busy}
      error={saving.error}
    >
      <div className="form-grid">
        <Field label="Name">
          <input required autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field
          label="Code"
          hint={country ? "Two-letter ISO code, e.g. IN" : item ? undefined : "Generated from the name"}
        >
          <input
            required
            disabled={!!item}
            maxLength={country ? 2 : 60}
            pattern={country ? "[A-Za-z]{2}" : undefined}
            value={shownCode}
            onChange={(e) => {
              setCode(e.target.value.toUpperCase());
              setCodeEdited(true);
            }}
          />
        </Field>
        {grade && (
          <Field label="Level" hint={item ? "1 is the most junior" : "Leave blank to place it above the highest grade"}>
            <input
              type="number"
              min={1}
              max={1000}
              required={!!item}
              value={level}
              onChange={(e) => setLevel(e.target.value)}
            />
          </Field>
        )}
      </div>
    </FormDialog>
  );
}

/** Archive an entry, first moving the active employees assigned to it. */
function ArchiveDialog({
  kind,
  item,
  revision,
  employees,
  onClose,
  onDone,
}: {
  kind: Kind;
  item: Reference;
  revision: number;
  employees: number;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const { refs } = useWorkspace();
  const { noun } = LISTS[kind];
  const others = (refs?.[kind] ?? []).filter((other) => keyOf(other) !== keyOf(item));
  const [target, setTarget] = useState("");
  const [date, setDate] = useState(today);
  const [reason, setReason] = useState("");
  const saving = useAction();
  const targetName = others.find((other) => keyOf(other) === target)?.name;

  async function save() {
    await api(`/reference-data/${kind}/${keyOf(item)}/archive`, {
      method: "POST",
      body: {
        expected_data_revision: revision,
        ...(employees && {
          move_to: target,
          effective_date: date,
          reason: reason.trim() || `${item.name} merged into ${targetName}`,
        }),
      },
    });
    onDone(
      employees
        ? `${integer(employees)} employees moved to ${targetName}; ${item.name} archived`
        : `${item.name} archived`,
    );
  }

  return (
    <FormDialog
      title={`Archive ${item.name}`}
      description={`An archived ${noun} is no longer offered for new assignments or salary bands. History keeps it, and you can restore it later.`}
      submitText={employees ? `Move ${integer(employees)} and archive` : "Archive"}
      onClose={onClose}
      onSubmit={(event) => {
        event.preventDefault();
        saving.run(save);
      }}
      submitting={saving.busy}
      error={saving.error}
    >
      {employees ? (
        <>
          <div className="notice warning">
            {integer(employees)} active employees are assigned to {item.name}. Choose where they move; each gets a dated
            assignment change in their history.
          </div>
          <div className="form-grid" style={{ marginTop: 15 }}>
            <Field label="Move employees to">
              <RefSelect required items={others} value={target} onChange={(e) => setTarget(e.target.value)} />
            </Field>
            <Field label="Effective date">
              <input type="date" required max={today()} value={date} onChange={(e) => setDate(e.target.value)} />
            </Field>
            <Field label="Reason" wide hint={targetName && `Leave blank for “${item.name} merged into ${targetName}”`}>
              <input maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
          </div>
        </>
      ) : (
        <p className="small-muted">No active employees are assigned to {item.name}, so nobody needs to move.</p>
      )}
    </FormDialog>
  );
}

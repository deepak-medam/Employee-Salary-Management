// Salary bands: a map of every band against actual pay, a what-if editor, and version history.
import { useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { api, withQuery, type Page, type Schema } from "../lib/api";
import { useInvalidate, useWorkspace } from "../lib/context";
import { dateLabel, integer, money, ratio, refName, signedRatio, today } from "../lib/format";
import { AsOfDate } from "../components/filters";
import {
  Btn,
  DataTable,
  Empty,
  Field,
  FormDialog,
  Pager,
  Panel,
  QueryView,
  RefSelect,
  Select,
  Toolbar,
  useAction,
  useToast,
} from "../components/ui";

type Cell = Schema["BandMapCell"];
type Version = Schema["BandVersion"];
type Range = { minimum: number; midpoint: number; maximum: number };
type Editing = { cell?: Cell; range?: Range; correction?: Version };

const RANGE_KEYS = ["minimum", "midpoint", "maximum"] as const;
/** Bands untouched for longer than this are flagged for review. */
const STALE_YEARS = 2;

const basisLabel = (basis: string) => (basis === "base" ? "base salary" : "full CTC");
const yearsSince = (date: string, asOf: string) =>
  (new Date(asOf).getTime() - new Date(date).getTime()) / (365.25 * 24 * 3600 * 1000);
/** The share of a band's employees paid within it (NaN when nobody is compared). */
const withinShare = (cell: Cell) => cell.within / (cell.below + cell.within + cell.above);

export function SalaryBands() {
  const { asOf, refs } = useWorkspace();
  const invalidate = useInvalidate();
  const toast = useToast();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const map = useQuery({
    queryKey: ["band-map", asOf],
    queryFn: ({ signal }) => api<Schema["BandMap"]>(withQuery("/salary-bands", { as_of: asOf }), { signal }),
  });

  return (
    <>
      <Toolbar
        filterLabel="Salary band date"
        actions={
          <Btn icon={<Plus size={16} />} onClick={() => setEditing({})}>
            Create band
          </Btn>
        }
      >
        <span className="small-muted">Bands and pay as of</span>
        <AsOfDate />
      </Toolbar>
      <QueryView query={map} label="Comparing bands with pay…">
        {({ cells }) => {
          if (!cells.length) {
            return (
              <Panel>
                <Empty
                  title="No salary bands or employees yet"
                  text="Create a band for a country and grade to compare pay with it."
                />
              </Panel>
            );
          }
          // Default to the band where pay fits worst, so the page opens on what needs attention.
          const banded = cells.filter((cell) => cell.version);
          const fit = (cell: Cell) => withinShare(cell) || 0;
          const selected =
            banded.find((cell) => cell.band_id === selectedId) ?? [...banded].sort((a, b) => fit(a) - fit(b))[0];
          return (
            <>
              <BandFindings cells={cells} asOf={asOf} />
              <BandMap
                cells={cells}
                selected={selected}
                onSelect={(cell) => setSelectedId(cell.band_id)}
                onCreate={(cell) => setEditing({ cell })}
              />
              {selected && (
                <BandDetail
                  key={`${selected.band_id}:${selected.version?.id}`}
                  cell={selected}
                  onEdit={(range) => setEditing({ cell: selected, range })}
                  onCorrect={(correction) => setEditing({ cell: selected, correction })}
                />
              )}
            </>
          );
        }}
      </QueryView>
      {editing && (
        <BandEditor
          {...editing}
          revision={map.data?.data_revision ?? refs?.data_revision ?? 0}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            invalidate();
            toast.notify("Salary band saved");
          }}
        />
      )}
      {toast.element}
    </>
  );
}

// --- Findings and map --------------------------------------------------------------------------

function BandFindings({ cells, asOf }: { cells: Cell[]; asOf: string }) {
  const banded = cells.filter((cell) => cell.version?.active);
  const uncovered = cells.filter((cell) => !cell.version?.active).reduce((sum, cell) => sum + cell.headcount, 0);
  const stale = banded.filter((cell) => yearsSince(cell.version!.effective_date, asOf) > STALE_YEARS);
  const trailing = banded.filter((cell) => Number(cell.midpoint_gap) < -0.02);
  const largestLag = Math.min(0, ...banded.map((cell) => Number(cell.midpoint_gap ?? 0)));
  const oldest = banded.map((cell) => cell.version!.effective_date).sort()[0];
  const gradeDefaults = banded.filter((cell) => !cell.job_title_id);
  const uniform = [...new Set(gradeDefaults.map((cell) => cell.grade_id))].filter((grade) => {
    const midpoints = gradeDefaults.filter((c) => c.grade_id === grade).map((c) => Number(c.version!.midpoint));
    return midpoints.length > 1 && Math.max(...midpoints) / Math.min(...midpoints) < 1.01;
  });
  const findings = [
    stale.length > 0 &&
      `${stale.length} of ${banded.length} bands have not been revised in over ${STALE_YEARS} years (oldest from ${dateLabel(oldest)}).`,
    trailing.length > 0 &&
      `Midpoints trail the actual median pay of their employees in ${trailing.length} bands, by up to ${signedRatio(largestLag).replace("-", "")}.`,
    uniform.length > 0 &&
      `${uniform.length} grade${uniform.length === 1 ? " has" : "s have"} the same band in every country, so bands do not reflect location.`,
    uncovered > 0 && `${integer(uncovered)} employees have no active band.`,
  ].filter((finding): finding is string => !!finding);
  if (!findings.length) return null;
  return (
    <div className="insight-headline">
      <ul className="insight-list">
        {findings.map((finding) => (
          <li key={finding}>{finding}</li>
        ))}
      </ul>
    </div>
  );
}

function BandMap({
  cells,
  selected,
  onSelect,
  onCreate,
}: {
  cells: Cell[];
  selected?: Cell;
  onSelect: (cell: Cell) => void;
  onCreate: (cell: Cell) => void;
}) {
  const { refs } = useWorkspace();
  const defaults = cells.filter((cell) => !cell.job_title_id);
  const roleBands = cells.filter((cell) => cell.job_title_id);
  const countries = [...new Set(defaults.map((cell) => cell.country))].sort();
  // Cells arrive in grade-level order, so the map reads from junior to senior.
  const grades = [...new Map(defaults.map((cell) => [cell.grade_id, cell.grade])).entries()];

  return (
    <Panel
      className="section-gap"
      title="Band map"
      subtitle="Each band's midpoint, the share of its employees paid within it, and how its midpoint compares with their median pay. Select a band to review it."
    >
      <div
        className="band-map"
        style={{ gridTemplateColumns: `minmax(90px, auto) repeat(${countries.length}, minmax(130px, 1fr))` }}
      >
        <span />
        {countries.map((country) => (
          <span key={country} className="heatmap-head">
            {refName(refs?.countries, country)}
          </span>
        ))}
        {grades.map(([gradeId, grade]) => [
          <span key={gradeId} className="heatmap-label">
            {grade}
          </span>,
          ...countries.map((country) => {
            const cell = defaults.find((c) => c.grade_id === gradeId && c.country === country);
            return (
              <BandMapCell
                key={gradeId + country}
                cell={cell}
                selected={!!cell?.band_id && cell.band_id === selected?.band_id}
                onSelect={onSelect}
                onCreate={onCreate}
              />
            );
          }),
        ])}
      </div>
      {roleBands.length > 0 && (
        <DataTable
          rows={roleBands}
          columns={[
            {
              id: "role",
              label: "Role-specific band",
              cell: (c) => (
                <button className="text-button" onClick={() => onSelect(c)}>
                  {c.job_title} · {c.grade} · {c.country}
                </button>
              ),
            },
            { id: "mid", label: "Midpoint", className: "amount", cell: (c) => money(c.version?.midpoint, true) },
            { id: "within", label: "Within band", className: "amount", cell: (c) => ratio(withinShare(c), 0) },
            { id: "gap", label: "Midpoint vs pay", className: "amount", cell: (c) => signedRatio(c.midpoint_gap) },
          ]}
        />
      )}
    </Panel>
  );
}

function BandMapCell({
  cell,
  selected,
  onSelect,
  onCreate,
}: {
  cell?: Cell;
  selected: boolean;
  onSelect: (cell: Cell) => void;
  onCreate: (cell: Cell) => void;
}) {
  if (!cell) return <span className="band-cell empty">—</span>;
  if (!cell.version) {
    return (
      <button type="button" className="band-cell missing" onClick={() => onCreate(cell)}>
        <strong>Add band</strong>
        <small>{integer(cell.headcount)} employees</small>
      </button>
    );
  }
  const within = withinShare(cell);
  return (
    <button
      type="button"
      className={"band-cell" + (cell.version.active ? "" : " retired")}
      aria-pressed={selected}
      style={{ "--fit": Number.isFinite(within) ? within : 1 } as CSSProperties}
      title={`${integer(cell.below)} below · ${integer(cell.within)} within · ${integer(cell.above)} above`}
      onClick={() => onSelect(cell)}
    >
      <strong>{money(cell.version.midpoint, true)}</strong>
      <small>
        {cell.version.active ? `${ratio(within, 0)} within` : "Retired"} · mid {signedRatio(cell.midpoint_gap)}
      </small>
    </button>
  );
}

// --- Band detail and what-if -------------------------------------------------------------------

/** What a band range means for a set of pays. */
function impact(pays: number[], range: Range) {
  const below = pays.filter((pay) => pay < range.minimum);
  const above = pays.filter((pay) => pay > range.maximum);
  return {
    within: pays.length ? (pays.length - below.length - above.length) / pays.length : null,
    below: below.length,
    above: above.length,
    costToMinimum: below.reduce((sum, pay) => sum + range.minimum - pay, 0),
    excess: above.reduce((sum, pay) => sum + pay - range.maximum, 0),
  };
}

function quantile(sorted: number[], p: number) {
  const rank = (sorted.length - 1) * p;
  const low = Math.floor(rank);
  return sorted[low] + (sorted[Math.min(low + 1, sorted.length - 1)] - sorted[low]) * (rank - low);
}

const roundThousand = (value: number) => Math.round(value / 1000) * 1000;

/** Suggested ranges derived from actual pay (``pays`` is sorted ascending). */
function presets(pays: number[], current: Range): [string, Range][] {
  const median = quantile(pays, 0.5);
  const around = (low: number, high: number) => ({
    minimum: roundThousand(low),
    midpoint: roundThousand(median),
    maximum: roundThousand(high),
  });
  return [
    ["Current band", current],
    ["Fit to pay (10th–90th percentile)", around(quantile(pays, 0.1), quantile(pays, 0.9))],
    ["Centre on median, ±20%", around(median * 0.8, median * 1.2)],
    [
      "Centre on median, keep width",
      around(median * (current.minimum / current.midpoint), median * (current.maximum / current.midpoint)),
    ],
  ];
}

function BandDetail({
  cell,
  onEdit,
  onCorrect,
}: {
  cell: Cell;
  onEdit: (range: Range) => void;
  onCorrect: (version: Version) => void;
}) {
  const { asOf, refs } = useWorkspace();
  const version = cell.version!;
  const current: Range = {
    minimum: Number(version.minimum),
    midpoint: Number(version.midpoint),
    maximum: Number(version.maximum),
  };
  const [proposal, setProposal] = useState<Range>(current);
  const pay = useQuery({
    queryKey: ["band-pay", cell.band_id, asOf],
    queryFn: ({ signal }) =>
      api<Schema["BandPay"]>(withQuery(`/salary-bands/${cell.band_id}/pay`, { as_of: asOf }), { signal }),
  });
  const valid = proposal.minimum > 0 && proposal.minimum < proposal.midpoint && proposal.midpoint < proposal.maximum;
  const changed = valid && RANGE_KEYS.some((key) => proposal[key] !== current[key]);
  const place = refName(refs?.countries, cell.country);

  return (
    <>
      <Panel
        className="section-gap"
        title={`${cell.job_title ? cell.job_title + " · " : ""}${cell.grade} · ${place}`}
        subtitle={`Compares ${basisLabel(version.comparison_basis)} · Version ${version.revision_no}, effective ${dateLabel(version.effective_date)}${version.active ? "" : " · Retired"}`}
      >
        <QueryView query={pay}>
          {(data) => {
            const pays = data.pays.map(Number);
            if (!pays.length) return <Empty title="No employees with pay in this band" />;
            const before = impact(pays, current);
            const after = valid ? impact(pays, proposal) : null;
            const compare = (id: string, label: string, show: (i: ReturnType<typeof impact>) => string) => ({
              id,
              label,
              now: show(before),
              next: after && changed ? show(after) : "—",
            });
            return (
              <div className="band-detail">
                <PayHistogram pays={pays} current={current} proposal={changed ? proposal : null} />
                <div className="band-whatif">
                  <div className="band-presets">
                    {presets(pays, current).map(([label, range]) => (
                      <button key={label} type="button" className="text-button" onClick={() => setProposal(range)}>
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="form-grid">
                    {RANGE_KEYS.map((key) => (
                      <Field key={key} label={key[0].toUpperCase() + key.slice(1)}>
                        <input
                          inputMode="decimal"
                          value={proposal[key] || ""}
                          onChange={(e) =>
                            setProposal({ ...proposal, [key]: Number(e.target.value.replace(/,/g, "")) || 0 })
                          }
                        />
                      </Field>
                    ))}
                  </div>
                  {!valid && <p className="small-muted">Minimum must be below midpoint, and midpoint below maximum.</p>}
                  <DataTable
                    rows={[
                      compare("within", "Paid within band", (i) => ratio(i.within, 0)),
                      compare("below", "Below minimum", (i) => integer(i.below)),
                      compare("above", "Above maximum", (i) => integer(i.above)),
                      compare("cost", "Yearly cost to reach minimum", (i) => money(i.costToMinimum, true)),
                      compare("excess", "Yearly pay above maximum", (i) => money(i.excess, true)),
                    ]}
                    columns={[
                      { id: "label", label: `${integer(pays.length)} employees`, cell: (row) => row.label },
                      { id: "now", label: "Current band", className: "amount", cell: (row) => row.now },
                      { id: "next", label: "Proposed band", className: "amount", cell: (row) => row.next },
                    ]}
                  />
                  <div className="action-row">
                    <Btn disabled={!changed} onClick={() => onEdit(proposal)}>
                      Save as new version…
                    </Btn>
                  </div>
                </div>
              </div>
            );
          }}
        </QueryView>
      </Panel>
      <BandHistory bandId={cell.band_id!} onCorrect={onCorrect} />
    </>
  );
}

/** Pay distribution (``pays`` sorted ascending) with the current and proposed ranges behind it. */
function PayHistogram({ pays, current, proposal }: { pays: number[]; current: Range; proposal: Range | null }) {
  const BINS = 30;
  const low = Math.min(pays[0], current.minimum, proposal?.minimum ?? Infinity) * 0.97;
  const high = Math.max(pays[pays.length - 1], current.maximum, proposal?.maximum ?? 0) * 1.03;
  const width = (high - low) / BINS;
  const counts = Array.from({ length: BINS }, () => 0);
  for (const pay of pays) counts[Math.min(BINS - 1, Math.floor((pay - low) / width))] += 1;
  const max = Math.max(...counts);
  const at = (value: number) => `${((value - low) / (high - low)) * 100}%`;
  const span = (range: Range) => ({
    left: at(range.minimum),
    width: `calc(${at(range.maximum)} - ${at(range.minimum)})`,
  });
  return (
    <div className="pay-histogram">
      <div className="pay-histogram-plot" role="img" aria-label="Distribution of employees' pay against the band">
        <span className="range current" style={span(current)} />
        <span className="mid current" style={{ left: at(current.midpoint) }} />
        {proposal && (
          <>
            <span className="range proposed" style={span(proposal)} />
            <span className="mid proposed" style={{ left: at(proposal.midpoint) }} />
          </>
        )}
        {counts.map((count, i) => (
          <i
            key={i}
            title={`${money(low + i * width, true)} – ${money(low + (i + 1) * width, true)}: ${integer(count)}`}
            style={{ height: `${(count / max) * 100}%` }}
          />
        ))}
      </div>
      <div className="pay-histogram-axis">
        <span>{money(low, true)}</span>
        <span>{money((low + high) / 2, true)}</span>
        <span>{money(high, true)}</span>
      </div>
      <div className="structure-legend">
        <span>
          <i className="legend-band" /> Current band and midpoint
        </span>
        {proposal && (
          <span>
            <i className="legend-proposed" /> Proposed band
          </span>
        )}
        <span>
          <i className="legend-box" /> Employees
        </span>
      </div>
    </div>
  );
}

function BandHistory({ bandId, onCorrect }: { bandId: string; onCorrect: (version: Version) => void }) {
  const [page, setPage] = useState(1);
  const history = useQuery({
    queryKey: ["band-history", bandId, page],
    queryFn: ({ signal }) =>
      api<Page<Version>>(withQuery(`/salary-bands/${bandId}/versions`, { page, page_size: 10 }), { signal }),
  });
  return (
    <Panel title="Version history" className="section-gap">
      <QueryView query={history}>
        {(data) => (
          <>
            <DataTable
              rows={data.items}
              columns={[
                { id: "date", label: "Effective date", cell: (v) => dateLabel(v.effective_date) },
                { id: "version", label: "Version", cell: (v) => "v" + v.revision_no },
                { id: "range", label: "Range", cell: (v) => `${money(v.minimum)} – ${money(v.maximum)}` },
                { id: "mid", label: "Midpoint", className: "amount", cell: (v) => money(v.midpoint) },
                { id: "status", label: "Status", cell: (v) => (v.active ? "Active" : "Retired") },
                { id: "reason", label: "Reason", cell: (v) => v.reason },
                {
                  id: "correct",
                  label: "",
                  cell: (v) => (
                    <button className="text-button" onClick={() => onCorrect(v)}>
                      Correct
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
  );
}

// --- Create, revise or correct a band ----------------------------------------------------------

function BandEditor({
  cell,
  range,
  correction,
  revision,
  onClose,
  onDone,
}: Editing & { revision: number; onClose: () => void; onDone: () => void }) {
  const { refs } = useWorkspace();
  const existing = cell?.band_id ? cell : undefined;
  const initial = correction ?? existing?.version;
  const [country, setCountry] = useState(cell?.country ?? "");
  const [grade, setGrade] = useState(cell?.grade_id ?? "");
  const [title, setTitle] = useState(cell?.job_title_id ?? "");
  const [basis, setBasis] = useState(initial?.comparison_basis ?? "base");
  const [amounts, setAmounts] = useState(() =>
    Object.fromEntries(RANGE_KEYS.map((key) => [key, String(range?.[key] ?? initial?.[key] ?? "")])),
  );
  const [active, setActive] = useState(initial?.active ?? true);
  const [date, setDate] = useState(correction?.effective_date ?? today());
  const [reason, setReason] = useState("");
  const saving = useAction();

  async function save() {
    const version = {
      expected_data_revision: revision,
      effective_date: date,
      reason,
      operation: correction ? "correction" : "revision",
      corrected_version_id: correction?.id ?? null,
      comparison_basis: basis,
      ...amounts,
      active,
    };
    await api(existing ? `/salary-bands/${existing.band_id}/versions` : "/salary-bands", {
      method: "POST",
      body: existing ? version : { ...version, country, grade_id: grade, job_title_id: title || null },
    });
    onDone();
  }

  return (
    <FormDialog
      title={correction ? "Correct band version" : existing ? "New band version" : "Create salary band"}
      description="Annual amounts in INR. A role-specific band overrides the grade's default band."
      onClose={onClose}
      onSubmit={(event) => {
        event.preventDefault();
        saving.run(save);
      }}
      submitting={saving.busy}
      error={saving.error}
    >
      <div className="form-grid">
        {!existing && (
          <>
            <Field label="Country">
              <RefSelect
                required
                items={refs?.countries}
                value={country}
                onChange={(e) => setCountry(e.target.value)}
              />
            </Field>
            <Field label="Grade">
              <RefSelect required items={refs?.job_grades} value={grade} onChange={(e) => setGrade(e.target.value)} />
            </Field>
            <Field label="Job title (optional)" wide>
              <RefSelect
                items={refs?.job_titles}
                placeholder="All titles in this grade"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </Field>
          </>
        )}
        <Field label="Compare with">
          <Select value={basis} onChange={(e) => setBasis(e.target.value)}>
            <option value="base">Annual base salary</option>
            <option value="ctc">Annual full CTC</option>
          </Select>
        </Field>
        {RANGE_KEYS.map((key) => (
          <Field key={key} label={key[0].toUpperCase() + key.slice(1)}>
            <input
              inputMode="decimal"
              required
              value={amounts[key]}
              onChange={(e) => setAmounts({ ...amounts, [key]: e.target.value })}
            />
          </Field>
        ))}
        <Field label="Effective date">
          <input
            type="date"
            required
            max={today()}
            disabled={!!correction}
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </Field>
        <Field label="Reason" wide>
          <textarea required maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <label className="checkbox-row wide">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Active band
        </label>
      </div>
    </FormDialog>
  );
}

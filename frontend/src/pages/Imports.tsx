// Spreadsheet import (preview, then import), the employee export, and import history.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileUp } from "lucide-react";
import { api, download, withQuery, type Page, type Schema } from "../lib/api";
import { useInvalidate, useWorkspace } from "../lib/context";
import { dateLabel, integer } from "../lib/format";
import { AsOfDate } from "../components/filters";
import { Btn, DataTable, ErrorBox, Field, Pager, Panel, QueryView, Toolbar, useAction } from "../components/ui";

type Preview = Schema["ImportPreview"];
type ImportRecord = Schema["ImportRecord"];
type RowError = Schema["ImportRowError"];
const ERRORS_PER_PAGE = 25;

export function Imports() {
  return (
    <>
      <ExportToolbar />
      <ImportPanel />
      <ImportHistory />
    </>
  );
}

function ExportToolbar() {
  const { asOf, refs } = useWorkspace();
  const [format, setFormat] = useState<"xlsx" | "csv">("xlsx");
  const exporting = useAction();

  function exportReport(chosen: "xlsx" | "csv") {
    setFormat(chosen);
    const request: Schema["Export"] = {
      time: { mode: "snapshot", as_of: asOf },
      measure: "ctc",
      group_by: "organization",
      expected_data_revision: refs?.data_revision,
      kind: "employees",
      format: chosen,
      exceptions_only: false,
      sort_by: "employee_code",
      include_custom_fields: true,
    };
    exporting.run(() =>
      download("/analytics/export", { method: "POST", body: request }, "compensation-report." + chosen),
    );
  }

  return (
    <>
      <Toolbar
        filterLabel="Compensation export options"
        actions={(["xlsx", "csv"] as const).map((option) => (
          <Btn
            key={option}
            secondary
            icon={<Download size={16} />}
            disabled={exporting.busy}
            onClick={() => exportReport(option)}
          >
            {exporting.busy && format === option ? "Preparing…" : option === "xlsx" ? "Download Excel" : "Download CSV"}
          </Btn>
        ))}
      >
        <span className="small-muted">Export active employees as of</span>
        <AsOfDate />
      </Toolbar>
      <ErrorBox error={exporting.error} />
    </>
  );
}

/** Cell edits and skipped rows made in the preview, sent with both the preview and the import. */
type Corrections = { cells: Record<string, Record<string, string>>; skip: number[] };
const NO_CORRECTIONS: Corrections = { cells: {}, skip: [] };

function ImportPanel() {
  const invalidate = useInvalidate();
  const [file, setFile] = useState<File>();
  const [inputKey, setInputKey] = useState(0); // Changing it clears the file input.
  const [preview, setPreview] = useState<Preview>();
  const [corrections, setCorrections] = useState(NO_CORRECTIONS);
  const [imported, setImported] = useState<ImportRecord>();
  const action = useAction();
  const busy = action.busy;

  function send<T>(path: string, fixes: Corrections, fields: Record<string, string> = {}) {
    const form = new FormData();
    form.append("file", file!);
    if (fixes.skip.length || Object.keys(fixes.cells).length) form.append("corrections", JSON.stringify(fixes));
    Object.entries(fields).forEach(([key, value]) => form.append(key, value));
    return action.run(() => api<T>(path, { method: "POST", body: form }));
  }

  async function runPreview(fixes: Corrections) {
    setImported(undefined);
    const result = await send<Preview>("/imports/preview", fixes);
    if (!result) return;
    setCorrections(fixes);
    setPreview(result);
  }

  async function runImport() {
    const record = await send<ImportRecord>("/imports", corrections, {
      expected_data_revision: String(preview!.data_revision),
    });
    if (!record) return;
    setImported(record);
    setPreview(undefined);
    setCorrections(NO_CORRECTIONS);
    setFile(undefined);
    setInputKey((key) => key + 1);
    invalidate();
  }

  return (
    <Panel
      className="section-gap"
      title="Import a spreadsheet"
      subtitle="One row per employee, identified by Employee ID. New IDs create employees; existing IDs are updated. Pay amounts are in INR."
    >
      <form
        className="panel-body form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          void runPreview(NO_CORRECTIONS);
        }}
      >
        <Field label="Spreadsheet file" hint="XLSX or CSV, with column headers in row 1">
          <input
            key={inputKey}
            type="file"
            required
            accept=".xlsx,.csv"
            disabled={busy}
            onChange={(event) => {
              setFile(event.target.files?.[0]);
              setPreview(undefined);
              setCorrections(NO_CORRECTIONS);
            }}
          />
        </Field>
        <ErrorBox error={action.error} />
        {imported && (
          <div className="notice">
            Imported {integer(imported.row_count)} rows from {imported.source_name}:{" "}
            {integer(imported.created_employees)} employees created, {integer(imported.updated_employees)} updated.
          </div>
        )}
        <div className="action-row">
          <Btn
            type="button"
            secondary
            onClick={() => action.run(() => download("/imports/template", {}, "employee-import-template.xlsx"))}
          >
            Download template
          </Btn>
          <Btn type="submit" icon={<FileUp size={16} />} disabled={!file || busy}>
            {busy && !preview ? "Checking…" : "Preview import"}
          </Btn>
        </div>
      </form>
      {preview && (
        <PreviewResult
          key={preview.file_name + JSON.stringify(corrections)}
          preview={preview}
          corrections={corrections}
          busy={busy}
          onRecheck={runPreview}
          onImport={runImport}
        />
      )}
    </Panel>
  );
}

const cellKey = (error: RowError) => `${error.row}|${error.column}`;

function PreviewResult({
  preview,
  corrections,
  busy,
  onRecheck,
  onImport,
}: {
  preview: Preview;
  corrections: Corrections;
  busy: boolean;
  onRecheck: (corrections: Corrections) => void;
  onImport: () => void;
}) {
  const [page, setPage] = useState(1);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [skip, setSkip] = useState<Set<number>>(new Set());
  const errors: Page<RowError> = {
    items: preview.errors.slice((page - 1) * ERRORS_PER_PAGE, page * ERRORS_PER_PAGE),
    total: preview.errors.length,
    page,
    page_size: ERRORS_PER_PAGE,
  };
  const additional = preview.columns.filter((column) => !column.field).map((column) => column.header);
  const corrected = Object.values(corrections.cells).reduce((sum, row) => sum + Object.keys(row).length, 0);
  const pending = Object.keys(drafts).length + skip.size;

  function recheck() {
    const cells = structuredClone(corrections.cells);
    for (const error of preview.errors) {
      const draft = drafts[cellKey(error)];
      if (draft === undefined || !error.column) continue;
      cells[error.row] = { ...cells[error.row], [error.column]: draft };
    }
    onRecheck({ cells, skip: [...corrections.skip, ...skip] });
  }

  return (
    <div className="panel-body form-stack">
      <p>
        <strong>{preview.file_name}</strong> · {integer(preview.row_count)} rows · {integer(preview.created_employees)}{" "}
        new employees · {integer(preview.updated_employees)} updated · {integer(preview.unchanged_employees)} unchanged
      </p>
      {additional.length > 0 && <p className="small-muted">Saved as additional fields: {additional.join(", ")}</p>}
      {preview.new_references.length > 0 && (
        <p className="small-muted">Will be created: {preview.new_references.join(", ")}</p>
      )}
      {preview.imported_before && <div className="notice warning">This file has been imported before.</div>}
      {(corrected > 0 || preview.skipped_rows > 0) && (
        <div className="notice">
          <span>
            Your file is unchanged; the import uses {integer(corrected)} corrected {corrected === 1 ? "cell" : "cells"}
            {preview.skipped_rows > 0 &&
              ` and leaves out ${integer(preview.skipped_rows)} skipped ${preview.skipped_rows === 1 ? "row" : "rows"}`}
            .{" "}
            <button type="button" className="text-button" disabled={busy} onClick={() => onRecheck(NO_CORRECTIONS)}>
              Undo corrections
            </button>
          </span>
        </div>
      )}
      {errors.total > 0 && (
        <form
          id="import-corrections"
          className="form-stack"
          onSubmit={(event) => {
            event.preventDefault();
            recheck();
          }}
        >
          <div className="notice warning">
            {integer(errors.total)} {errors.total === 1 ? "row has an error" : "rows have errors"}. Correct a value
            below, or skip the row, then recheck. Nothing is imported until every row is valid.
          </div>
          <CellSuggestions />
          <DataTable
            rows={errors.items}
            columns={[
              { id: "row", label: "Row", cell: (error) => error.row },
              { id: "column", label: "Column", cell: (error) => error.column ?? "—" },
              { id: "message", label: "Problem", cell: (error) => error.message },
              {
                id: "fix",
                label: "Correct value",
                cell: (error) =>
                  error.column ? (
                    <input
                      className="cell-input"
                      aria-label={`Row ${error.row} ${error.column}`}
                      list={suggestionList(error.column)}
                      placeholder={/date/i.test(error.column) ? "YYYY-MM-DD" : "Enter a value"}
                      disabled={skip.has(error.row)}
                      value={drafts[cellKey(error)] ?? error.value ?? ""}
                      onChange={(e) => setDrafts({ ...drafts, [cellKey(error)]: e.target.value })}
                    />
                  ) : (
                    <span className="small-muted">Fix in the file, or skip</span>
                  ),
              },
              {
                id: "skip",
                label: "Skip row",
                cell: (error) => (
                  <input
                    type="checkbox"
                    aria-label={`Skip row ${error.row}`}
                    checked={skip.has(error.row)}
                    onChange={(e) => {
                      const next = new Set(skip);
                      if (e.target.checked) next.add(error.row);
                      else next.delete(error.row);
                      setSkip(next);
                    }}
                  />
                ),
              },
            ]}
          />
          <Pager data={errors} onPage={setPage} />
        </form>
      )}
      <div className="action-row">
        {errors.total > 0 && (
          <Btn type="submit" form="import-corrections" secondary disabled={busy || !pending}>
            {busy ? "Checking…" : "Recheck"}
          </Btn>
        )}
        <Btn disabled={busy || errors.total > 0 || preview.row_count === 0} onClick={onImport}>
          {busy ? "Importing…" : `Import ${integer(preview.row_count)} ${preview.row_count === 1 ? "row" : "rows"}`}
        </Btn>
      </div>
    </div>
  );
}

/** Columns whose valid values are known, and the id of the list suggesting them. */
const SUGGESTED = {
  Country: "countries",
  Department: "departments",
  "Job Title": "job_titles",
  Grade: "job_grades",
} as const;
const suggestionList = (column: string) =>
  column in SUGGESTED
    ? `suggest-${SUGGESTED[column as keyof typeof SUGGESTED]}`
    : column === "Status"
      ? "suggest-status"
      : undefined;

function CellSuggestions() {
  const { refs } = useWorkspace();
  return (
    <>
      {Object.values(SUGGESTED).map((kind) => (
        <datalist key={kind} id={`suggest-${kind}`}>
          {refs?.[kind]
            .filter((item) => item.active)
            .map((item) => (
              <option key={item.code} value={kind === "countries" ? item.code : item.name}>
                {kind === "countries" ? item.name : undefined}
              </option>
            ))}
        </datalist>
      ))}
      <datalist id="suggest-status">
        <option value="active" />
        <option value="archived" />
      </datalist>
    </>
  );
}

function ImportHistory() {
  const [page, setPage] = useState(1);
  const history = useQuery({
    queryKey: ["imports", page],
    queryFn: ({ signal }) => api<Page<ImportRecord>>(withQuery("/imports", { page }), { signal }),
  });
  return (
    <Panel title="Import history">
      <QueryView query={history}>
        {(data) => (
          <>
            <DataTable
              rows={data.items}
              columns={[
                { id: "file", label: "File", cell: (record) => record.source_name },
                { id: "date", label: "Imported", cell: (record) => dateLabel(record.recorded_at) },
                { id: "rows", label: "Rows", className: "amount", cell: (record) => integer(record.row_count) },
                {
                  id: "created",
                  label: "Created",
                  className: "amount",
                  cell: (record) => integer(record.created_employees),
                },
                {
                  id: "updated",
                  label: "Updated",
                  className: "amount",
                  cell: (record) => integer(record.updated_employees),
                },
              ]}
              emptyTitle="No imports yet"
              emptyText="Imported spreadsheets will appear here."
            />
            <Pager data={data} onPage={setPage} />
          </>
        )}
      </QueryView>
    </Panel>
  );
}

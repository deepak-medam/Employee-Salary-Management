// Every recorded change, filterable by entity type and action.
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowUpRight } from "lucide-react";
import { api, withQuery, type Page, type Schema } from "../lib/api";
import { pretty } from "../lib/format";
import { Btn, DataTable, Pager, Panel, QueryView, Select, Tag, Toolbar, usePage } from "../components/ui";

type AuditEvent = Schema["AuditEvent"];

const EMPLOYEE_ENTITIES = ["employee", "compensation", "assignment", "status"];
const ENTITIES = [...EMPLOYEE_ENTITIES, "salary_band", "countries", "departments", "job_titles", "job_grades"];
const ACTIONS = ["create", "update", "revision", "correction"];

export function AuditLog() {
  const [params] = useSearchParams();
  const [entity, setEntity] = useState(params.get("entity_type") ?? "");
  const [action, setAction] = useState("");
  const [page, setPage] = usePage(entity + action);
  const [selected, setSelected] = useState<AuditEvent | null>(null);
  const path = withQuery("/audit-events", { entity_type: entity, action, page, page_size: 25 });
  const events = useQuery({
    queryKey: ["audit", path],
    queryFn: ({ signal }) => api<Page<AuditEvent>>(path, { signal }),
  });
  const filter = (label: string, all: string, value: string, options: string[], set: (value: string) => void) => (
    <Select aria-label={label} value={value} onChange={(e) => set(e.target.value)}>
      <option value="">{all}</option>
      {options.map((option) => (
        <option value={option} key={option}>
          {pretty(option)}
        </option>
      ))}
    </Select>
  );

  return (
    <>
      <Toolbar filterLabel="Audit filters">
        {filter("Entity type", "All entity types", entity, ENTITIES, setEntity)}
        {filter("Audit action", "All actions", action, ACTIONS, setAction)}
      </Toolbar>
      <Panel>
        <QueryView query={events}>
          {(data) => (
            <>
              <DataTable
                rows={data.items}
                columns={[
                  { id: "date", label: "Recorded at", cell: (r) => new Date(r.recorded_at).toLocaleString() },
                  { id: "entity", label: "Entity", cell: (r) => pretty(r.entity_type) },
                  { id: "action", label: "Action", cell: (r) => <Tag value={r.action} /> },
                  { id: "reason", label: "Reason", cell: (r) => r.reason },
                  {
                    id: "actor",
                    label: "Actor",
                    cell: (r) => <span title={r.actor_id}>{r.actor_id.slice(0, 8)}…</span>,
                  },
                  { id: "source", label: "Source", cell: (r) => (r.import_batch_id ? "Import" : "Manual") },
                  {
                    id: "detail",
                    label: "",
                    cell: (r) => (
                      <button className="text-button" onClick={() => setSelected(r)}>
                        Details <ArrowUpRight size={13} />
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
      {selected && (
        <Panel
          title="Event detail"
          className="section-gap"
          action={
            <Btn small secondary onClick={() => setSelected(null)}>
              Close
            </Btn>
          }
        >
          <div className="panel-body details-grid">
            {Object.entries(selected).map(([key, value]) => (
              <div className="detail-field" key={key}>
                <small>{pretty(key)}</small>
                <strong>{String(value ?? "—")}</strong>
              </div>
            ))}
          </div>
          {selected.import_batch_id && (
            <div className="panel-body">
              <Link className="text-button" to="/imports">
                Open import history <ArrowUpRight size={13} />
              </Link>
            </div>
          )}
          {EMPLOYEE_ENTITIES.includes(selected.entity_type) && (
            <div className="panel-body">
              <Link className="text-button" to={"/employees/" + selected.entity_id}>
                Open employee <ArrowUpRight size={13} />
              </Link>
            </div>
          )}
        </Panel>
      )}
    </>
  );
}

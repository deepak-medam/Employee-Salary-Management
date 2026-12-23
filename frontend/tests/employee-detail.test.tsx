// @vitest-environment jsdom
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { today } from "../src/lib/format";
import { EmployeeDetail } from "../src/pages/EmployeeDetail";
import { references, renderPage, stubApi, type Request } from "./render";

const version = { revision_no: 1, recorded_at: "2026-01-01T00:00:00Z", recorded_by: "hr", import_batch_id: null };
const employee = {
  id: "e1",
  employee_code: "0001",
  full_name: "Avery Test",
  work_email: null,
  joining_date: "2024-01-01",
  as_of: today(),
  data_revision: 7,
  custom_fields: {},
  compensation: null,
  salary_band: null,
  resolved: {
    id: "e1",
    employee_code: "0001",
    full_name: "Avery Test",
    country: "IN",
    department_id: "eng",
    job_title_id: "dev",
    grade_id: "g1",
    status: "archived",
    band_position: "unavailable",
    amount_inr: null,
    compa_ratio: null,
    salary_effective_date: null,
  },
};

function backend(statusesToday: boolean) {
  return ({ method, path }: Request) => {
    if (path === "/reference-data") return references;
    if (path.startsWith("/employees/e1?")) return employee;
    if (method === "POST") return { id: "new", data_revision: 8 };
    const items = path.startsWith("/employees/e1/statuses")
      ? [
          {
            ...version,
            id: "s1",
            effective_date: statusesToday ? today() : "2025-01-01",
            status: "archived",
            reason: "Left",
          },
        ]
      : [];
    return { items, total: items.length, page: 1, page_size: 25 };
  };
}

async function restore(reason: string) {
  await userEvent.click(await screen.findByRole("button", { name: "Restore / activate" }));
  const dialog = screen.getByRole("dialog", { name: "Restore employee" });
  await userEvent.type(within(dialog).getByLabelText("Reason for change"), reason);
  return dialog;
}

describe("Employee detail", () => {
  it("corrects a status change made earlier the same day", async () => {
    const requests = stubApi(backend(true));
    renderPage(<EmployeeDetail />, { path: "/employees/e1", route: "/employees/:id" });
    const dialog = await restore("Archived by mistake");
    expect(await within(dialog).findByText(/already a status change recorded/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save status" }));
    expect(requests.find((r) => r.method === "POST")?.body).toMatchObject({
      status: "active",
      effective_date: today(),
      operation: "correction",
      corrected_version_id: "s1",
    });
  });

  it("records a new revision on a date without a change", async () => {
    const requests = stubApi(backend(false));
    renderPage(<EmployeeDetail />, { path: "/employees/e1", route: "/employees/:id" });
    const dialog = await restore("Returned");
    expect(within(dialog).queryByText(/already a status change/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save status" }));
    expect(requests.find((r) => r.method === "POST")?.body).toMatchObject({
      operation: "revision",
      corrected_version_id: null,
    });
  });

  it("allows a salary revision only on dates when the employee was active", async () => {
    stubApi(({ method, path }) => {
      if (path === "/reference-data") return references;
      if (path.startsWith("/employees/e1?")) {
        // Archived today, active before.
        const status = path.includes(`as_of=${today()}`) ? "archived" : "active";
        return { ...employee, resolved: { ...employee.resolved, status } };
      }
      if (method === "GET") return { items: [], total: 0, page: 1, page_size: 25 };
      throw Error(`Unexpected ${method} ${path}`);
    });
    renderPage(<EmployeeDetail />, { path: "/employees/e1", route: "/employees/:id" });
    await userEvent.click(await screen.findByRole("button", { name: "Salary revision" }));
    const dialog = screen.getByRole("dialog", { name: "Record salary revision" });
    expect(await within(dialog).findByText(/is not active on/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Save change" })).toBeDisabled();

    const date = within(dialog).getByLabelText("Effective date");
    await userEvent.clear(date);
    await userEvent.type(date, "2025-03-01");
    expect(await within(dialog).findByText("Applicable salary band")).toBeInTheDocument();
    await waitFor(() => expect(within(dialog).queryByText(/is not active on/)).not.toBeInTheDocument());
    expect(within(dialog).getByRole("button", { name: "Save change" })).toBeEnabled();
  });
});

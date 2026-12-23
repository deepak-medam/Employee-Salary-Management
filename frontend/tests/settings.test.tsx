// @vitest-environment jsdom
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { today } from "../src/lib/format";
import { Settings } from "../src/pages/Settings";
import { references, renderPage, stubApi, type Request } from "./render";

function backend({ method, path }: Request) {
  if (path === "/reference-data") return references;
  if (path === "/analytics/query") return { groups: [{ key: "eng", label: "Engineering", headcount: 3 }] };
  if (path.startsWith("/salary-bands")) return { cells: [] };
  if (method === "POST" && path.endsWith("/archive")) return { ...references.departments[0], active: false };
  if (method === "PATCH") return { ...references.departments[2], active: true };
  if (method === "POST" && path.startsWith("/reference-data/")) return references.job_grades[1];
  throw Error(`Unexpected ${method} ${path}`);
}

const row = async (name: string) => (await screen.findByText(name)).closest("tr")!;

describe("Settings", () => {
  it("moves assigned employees before archiving a department", async () => {
    const requests = stubApi(backend);
    renderPage(<Settings />);
    await within(await row("Engineering")).findByText("3");
    await userEvent.click(within(await row("Engineering")).getByRole("button", { name: /Archive/ }));

    const dialog = screen.getByRole("dialog", { name: "Archive Engineering" });
    expect(dialog).toHaveTextContent("3 active employees are assigned to Engineering");
    const target = within(dialog).getByLabelText("Move employees to");
    expect(within(target).queryByRole("option", { name: /Legacy/ })).not.toBeInTheDocument();
    await userEvent.selectOptions(target, "Operations");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move 3 and archive" }));

    expect(requests.find((r) => r.path.endsWith("/archive"))).toEqual({
      method: "POST",
      path: "/reference-data/departments/eng/archive",
      body: {
        expected_data_revision: 7,
        move_to: "ops",
        effective_date: today(),
        reason: "Engineering merged into Operations",
      },
    });
  });

  it("archives an unused entry without a move, and restores archived ones", async () => {
    const requests = stubApi(backend);
    renderPage(<Settings />);
    await userEvent.click(within(await row("Operations")).getByRole("button", { name: /Archive/ }));
    const dialog = screen.getByRole("dialog", { name: "Archive Operations" });
    expect(dialog).toHaveTextContent("nobody needs to move");
    await userEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
    expect(requests.find((r) => r.path.endsWith("/archive"))?.body).toEqual({ expected_data_revision: 7 });

    await userEvent.click(within(await row("Legacy")).getByRole("button", { name: /Restore/ }));
    expect(requests.find((r) => r.method === "PATCH")).toMatchObject({
      path: "/reference-data/departments/old",
      body: { active: true },
    });
  });

  it("derives a new entry's code from its name", async () => {
    stubApi(backend);
    renderPage(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add department" }));
    await userEvent.type(screen.getByLabelText("Name", { exact: true }), "Customer Success");
    expect(screen.getByLabelText(/^Code/)).toHaveValue("CUSTOMER_SUCCESS");
  });

  it("sets a grade's level when adding it", async () => {
    const requests = stubApi(backend);
    renderPage(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: /Grades/ }));
    expect(await screen.findByText("G2 · Level 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add grade" }));
    const dialog = screen.getByRole("dialog", { name: "Add grade" });
    await userEvent.type(within(dialog).getByLabelText("Name", { exact: true }), "Grade 3");
    await userEvent.type(within(dialog).getByLabelText(/^Level/), "3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add grade" }));
    expect(requests.find((r) => r.method === "POST" && r.path === "/reference-data/job_grades")?.body).toMatchObject({
      code: "GRADE_3",
      name: "Grade 3",
      level: 3,
    });
  });
});

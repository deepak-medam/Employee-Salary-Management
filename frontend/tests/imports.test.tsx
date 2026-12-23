// @vitest-environment jsdom
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Imports } from "../src/pages/Imports";
import { references, renderPage, stubApi, type Request } from "./render";

const preview = (errors: object[], extra: object = {}) => ({
  file_name: "people.xlsx",
  data_revision: 7,
  row_count: 3,
  columns: [{ header: "Employee ID", field: "Employee ID" }],
  created_employees: 3,
  updated_employees: 0,
  unchanged_employees: 0,
  new_references: [],
  errors,
  skipped_rows: 0,
  imported_before: false,
  ...extra,
});
const errors = [
  { row: 2, column: "Grade", value: "G9", message: "Unknown grade." },
  { row: 3, column: null, value: null, message: "Only active employees can receive a salary revision." },
];

/** The corrections sent with a request, read from its multipart form. */
const sent = (request?: Request) => {
  const value = (request?.body as FormData | undefined)?.get("corrections");
  return value ? JSON.parse(String(value)) : null;
};

describe("Import preview", () => {
  it("corrects a cell and skips a row without editing the file", async () => {
    const requests = stubApi(({ method, path, body }) => {
      if (path === "/reference-data") return references;
      if (path.startsWith("/imports?")) return { items: [], total: 0, page: 1, page_size: 25 };
      if (path === "/imports/preview") {
        return (body as FormData).has("corrections") ? preview([], { row_count: 2, skipped_rows: 1 }) : preview(errors);
      }
      if (method === "POST" && path === "/imports") return { row_count: 2, source_name: "people.xlsx" };
      throw Error(`Unexpected ${method} ${path}`);
    });
    renderPage(<Imports />);
    await userEvent.upload(screen.getByLabelText(/Spreadsheet file/), new File(["x"], "people.xlsx"));
    // jsdom's form validation does not see uploaded files, so submit the form directly.
    fireEvent.submit(screen.getByRole("button", { name: "Preview import" }).closest("form")!);

    const grade = await screen.findByLabelText("Row 2 Grade");
    expect(grade).toHaveValue("G9");
    expect(screen.getByRole("button", { name: /Import 3 rows/ })).toBeDisabled();
    expect(screen.getByText("Fix in the file, or skip")).toBeInTheDocument();
    await userEvent.clear(grade);
    await userEvent.type(grade, "Grade 1");
    await userEvent.click(screen.getByLabelText("Skip row 3"));
    await userEvent.click(screen.getByRole("button", { name: "Recheck" }));

    const fixes = { cells: { 2: { Grade: "Grade 1" } }, skip: [3] };
    const previews = requests.filter((r) => r.path === "/imports/preview");
    expect(sent(previews.at(-1))).toEqual(fixes);
    expect(await screen.findByText(/uses 1 corrected cell and leaves out 1 skipped row\./)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Import 2 rows" }));
    const imported = requests.find((r) => r.method === "POST" && r.path === "/imports");
    expect(sent(imported)).toEqual(fixes);
    expect((imported?.body as FormData).get("expected_data_revision")).toBe("7");
    expect(await screen.findByText(/Imported 2 rows from people.xlsx/)).toBeInTheDocument();
    expect(within(document.body).queryByText(/corrected cell/)).not.toBeInTheDocument();
  });
});

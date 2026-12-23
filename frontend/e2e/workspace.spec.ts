// End-to-end checks against a running backend and dev server (see playwright.config.ts).
// E2E_HR_EMAIL / E2E_HR_PASSWORD sign in; E2E_ALLOW_WRITES=1 also runs the import test, which adds data.
import { expect, test, type Page } from "@playwright/test";

const email = process.env.E2E_HR_EMAIL;
const password = process.env.E2E_HR_PASSWORD;

async function signIn(page: Page) {
  if (!email || !password) throw Error("Set E2E_HR_EMAIL and E2E_HR_PASSWORD.");
  await page.goto("/");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Compensation overview" })).toBeVisible();
}

const open = (page: Page, link: string) =>
  page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: link, exact: true }).click();
const heading = (page: Page, name: string) => page.getByRole("heading", { name, exact: true });

test("every page loads without errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await signIn(page);

  await expect(heading(page, "Compensation trend")).toBeVisible();
  await expect(heading(page, "Compensation by department")).toBeVisible();
  await expect(page.getByText("Employer contributions", { exact: false })).toBeVisible();

  await open(page, "Employees");
  const search = page.getByRole("textbox", { name: "Search employee directory" });
  await expect(search).toBeVisible();
  await page.keyboard.press("Control+k");
  await expect(search).toBeFocused();
  await page.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(heading(page, "Current annual compensation")).toBeVisible();
  await page.getByRole("button", { name: "Salary revision", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Record salary revision" });
  await expect(dialog.getByRole("heading", { name: "Applicable salary band" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  await open(page, "Analytics");
  await expect(heading(page, "Where pay falls outside band")).toBeVisible();
  for (const [view, title] of [
    ["Pay structure", "Grade details"],
    ["Pay equity", "Widest pay ranges for the same role"],
    ["Workforce change", "What drove the CTC change?"],
  ]) {
    await page.getByRole("button", { name: view, exact: true }).click();
    await expect(heading(page, title)).toBeVisible();
  }

  await open(page, "Salary bands");
  await expect(heading(page, "Band map")).toBeVisible();
  await expect(heading(page, "Version history")).toBeVisible();

  await open(page, "Import & export");
  await expect(heading(page, "Import a spreadsheet")).toBeVisible();

  await open(page, "Settings");
  await expect(page.getByRole("button", { name: "Departments" })).toBeVisible();

  await open(page, "Audit log");
  await expect(page.getByRole("button", { name: "Details" }).first()).toBeVisible();

  expect(errors).toEqual([]);
});

test("a spreadsheet is previewed, imported and shown on the employee page", async ({ page }) => {
  test.skip(!process.env.E2E_ALLOW_WRITES, "Adds an employee; set E2E_ALLOW_WRITES=1 on a disposable database.");
  await signIn(page);
  await open(page, "Import & export");
  const code = "E2E-" + Date.now();
  await page.locator("input[type=file]").setInputFiles({
    name: "e2e-import.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "Employee ID,Full Name,Joining Date,Country,Department,Job Title,Grade,Base Salary," +
        "Fixed Allowance,Annual Variable,Employer Contributions,Annual Benefits,Annual Equity,Office\n" +
        `${code},Integration Employee,2025-01-01,IN,Engineering,Developer,G1,950000,0,0,0,0,0,Pune\n`,
    ),
  });
  await page.getByRole("button", { name: "Preview import" }).click();
  await expect(page.getByText("Saved as additional fields: Office")).toBeVisible();
  const importButton = page.getByRole("button", { name: "Import 1 row" });
  await expect(importButton).toBeEnabled();
  await importButton.click();
  await expect(page.getByText(/Imported 1 rows from e2e-import\.csv/)).toBeVisible();

  await open(page, "Employees");
  await page.getByLabel("Search employee directory").fill(code);
  await page.getByRole("link", { name: "Integration Employee", exact: true }).click();
  await expect(heading(page, "Current annual compensation")).toBeVisible();
  await expect(page.getByText("Pune", { exact: true })).toBeVisible();
});

# Architecture and data design

ACME’s HR manager uses the app to maintain employee compensation and answer questions about how the organization pays its people. The system supports a 10,000-employee dataset across multiple countries. All pay is recorded and reported in INR. [Product requirements](Requirements.md)

## System architecture

![The HR manager uses a React interface that calls the FastAPI backend. The backend reads and writes a single PostgreSQL database.](images/architecture.svg)

The backend is a modular monolith. A salary revision can update compensation history and write an audit event in one database transaction. An import can apply the same rules to a spreadsheet and write every accepted change in one transaction. The API handles both operations, including spreadsheet validation and import confirmation.

| Part | Responsibility |
| --- | --- |
| React and TypeScript | Employee directory and profiles, salary band management, reporting, spreadsheet preview and corrections, and administration. Pages load on demand and use types generated from the FastAPI OpenAPI schema. |
| FastAPI feature modules | Authentication, employee and reference-data changes, band rules, reporting, imports, and exports. Each feature module owns its API and business rules. |
| Shared backend logic | `money.py` annualizes and validates pay. `population.py` resolves which employees, assignments, pay, and bands apply on a report date. `organization.py` handles versioning, data revisions, and audits. |
| PostgreSQL | Employee records, effective-dated history, reference data, sessions, audit events, and import receipts. Foreign keys and constraints enforce the relationships and valid monetary ranges. |

## Data model and reporting

![Employees have separate dated assignment, status, and compensation records. Country, grade, and optional job title define a salary band scope with its own dated versions.](images/data-model.svg)

- **Identity and history.** An internal employee ID links the three histories. The unique employee code identifies rows in spreadsheets. Initial assignment, status, and any initial compensation take effect on the joining date. A new effective date adds a version. A same-date correction adds another revision, and the previous version stays in the history. Names, email addresses, and custom fields are current profile values. [Database schema](../backend/app/models.py)
- **Pay and bands.** Pay uses exact decimals in INR. CTC combines base salary, fixed allowances, variable pay, employer contributions, benefits, and equity. Monthly base pay and fixed allowances are annualized, and the other components are entered as annual amounts. Employees without a salary still count in active headcount, and pay coverage shows the gap. A role-specific band takes priority over the country-and-grade default. The band defines whether to compare annual base pay or annual CTC. [Pay calculations](../backend/app/money.py) · [Band resolution](../backend/app/population.py)
- **Historical reports.** For a selected date, the system picks the latest assignment, status, pay, and band versions effective by that date. The highest revision wins on a shared date. Active headcount and pay totals use that population, and drill-downs and exports use the same filters and pay definitions. Pay Structure compares a grade’s median with the pooled median of the preceding distinct seniority level in the report. [Reports](../backend/app/reports.py) · [Pay insights](../backend/app/insights.py)
- **Reference changes and audits.** Archiving a country, department, title, or grade preserves references in history. HR chooses a replacement when active employees still use the entry, and the moves are recorded as dated assignment changes in the archive transaction. Audit events record the actor, action, reason, and related version or import batch when available. [Reference management and audit](../backend/app/organization.py)

## Spreadsheet import and export

![Upload, preview, confirm, and commit. HR can correct the preview and recheck it. The backend revalidates the file before writing changes in one transaction.](images/spreadsheet-import.svg)

1. **Upload.** The importer reads a CSV or the first XLSX worksheet with headers in row 1. It recognizes template headers and common aliases, rejects duplicate headers, and keeps extra columns as employee fields.
2. **Preview.** FastAPI validates the file and shows employee counts, proposed reference additions, row errors, and the organization’s data revision. HR can correct cells or skip rows and recheck the file before making any employee changes.
3. **Confirm.** The browser sends the file again with the corrections and preview revision. The API checks the revision against the database and reruns validation. A stale revision requires a new preview.
4. **Commit.** One transaction saves the new and updated records, audit events, and batch receipt. A failed import rolls back the transaction. The receipt records the filename, source hash, and row counts.

New employee codes create profiles. Existing codes can update identity fields or append dated records. Blank cells keep existing values, and rows for one employee apply in file order. A pay change requires the employee to be active on its effective date, including status changes already planned in the same file. Filtered reports and employee breakdowns can be exported as XLSX or CSV. [Import logic](../backend/app/imports.py) · [Export formats](../backend/app/exports.py)

## Runtime decisions and trade-offs

- **Local runtime.** Vite serves the frontend and proxies API requests to FastAPI. The `init-db` command creates the schema and the initial HR account in an empty PostgreSQL database. An existing portable Windows PostgreSQL instance can be started automatically when `LOCAL_POSTGRES` is enabled. Schema setup uses SQLAlchemy metadata. Changes to an existing schema will need an explicit upgrade step. [Setup instructions](../README.md)
- **Access controls.** The app has one HR manager role. The API checks cookie-backed sessions and requires a CSRF token for authenticated writes. Organization changes use a data revision to detect edits made after a form or preview was loaded. [Authentication](../backend/app/auth.py) · [Data revision checks](../backend/app/organization.py)
- **Scope.** Countries are available as reporting dimensions. Using INR throughout gives every salary and band a common comparison basis and keeps exchange-rate maintenance outside this release. The first-sheet convention and in-request import processing simplify the onboarding flow. Many concurrent imports or long-running uploads would be a reason to revisit processing in a worker.

## Verification and submission

Directory queries are paginated, and PostgreSQL computes grouped report totals. Version tables have indexes for finding the applicable record by parent, effective date, and revision. A PostgreSQL integration test imports the bundled 10,000-employee workbook and checks that the report counts the full population. [Workbook integration test](../backend/tests/integration/test_imports_api.py)

Backend unit and PostgreSQL integration tests cover pay calculations, dated history, report populations, and import validation. Frontend tests cover forms and API interactions. Playwright checks page navigation and a confirmed spreadsheet import. CI runs the backend and frontend suites, linting, format checks, and the frontend production build. [CI workflow](../.github/workflows/ci.yml)

The `seed-demo` command loads the bundled 10,000-employee workbook through the application’s import logic in a fresh database. In the same transaction it creates synthetic base-pay bands for each populated country and grade. The band minimum, midpoint, and maximum use the 10th, 50th, and 90th percentiles of that cohort’s annual base pay, effective on the last joining date in the workbook. [Seed command](../backend/app/cli.py)

The [Render Blueprint](../render.yaml) builds React and runs FastAPI on one HTTPS origin. FastAPI serves the built UI and keeps the API under `/api/v1`. The Blueprint provisions PostgreSQL and links it to the web service over Render’s private network. The service initializes the database and applies the idempotent demo seed before serving requests. [Render deployment instructions](../README.md#deploy-on-render)

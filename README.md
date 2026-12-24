# Employee Salary Management

Manage employee compensation, salary bands, analytics, and spreadsheet imports in one HR application.
All compensation and salary band amounts are in Indian rupees (INR).

## Run locally

Use Python 3.12, Node.js 24, and PostgreSQL 16. For a new setup, create an empty PostgreSQL database and set `DATABASE_URL` in `.env`. If you already have the portable Windows PostgreSQL installation under `%LOCALAPPDATA%\EmployeeSalaryManagement`, set `LOCAL_POSTGRES=true` in `.env`. The backend uses the project's database URL and starts that local instance when needed.

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e './backend[test]'
.\.venv\Scripts\python.exe -m app.cli bootstrap
npm.cmd --prefix frontend ci
```

Set the HR email and a password of at least 12 characters in `.env` before bootstrapping. Bootstrap creates the tables and initial account. After this one-time setup, run these two commands in separate terminals from the project root.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --no-access-log
npm.cmd --prefix frontend run dev
```

The backend checks the database connection at startup. Open the [app](http://127.0.0.1:5173). The backend also serves [API documentation](http://127.0.0.1:8000/docs).

## Demo and tests

On **Import & export**, preview and import the [small CSV](examples/onboarding.csv) or the [10,000-employee workbook](examples/synthetic-employees-10000.xlsx). Download the template to see the recognized columns. Each row is keyed by Employee ID: new IDs create employees, existing IDs are updated, and other columns are saved as additional fields. If rows have errors, correct the values or skip the rows in the preview, then recheck; your file is left unchanged. Enter all pay amounts in INR.

Unit tests need no database. Set TEST_DATABASE_URL to a separate PostgreSQL database to include the integration tests.

```powershell
.\.venv\Scripts\python.exe -m ruff check backend
.\.venv\Scripts\python.exe -m ruff format --check backend
.\.venv\Scripts\python.exe -m pytest backend
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run format:check
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

GitHub Actions runs the same checks, with a PostgreSQL service for the integration tests, on every push to main and every pull request.

With the app running, `npm.cmd --prefix frontend run test:e2e` signs in with `E2E_HR_EMAIL` and `E2E_HR_PASSWORD` and checks every page. Set `PLAYWRIGHT_CHANNEL=msedge` to use the installed Edge browser. The spreadsheet import test adds an employee, so it runs only when `E2E_ALLOW_WRITES=1` is set, against a disposable database.

Run npm.cmd --prefix frontend run generate:api with the backend running after changing API contracts.

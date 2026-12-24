# Employee Salary Management

## Demo

  - [Watch the video walkthrough](https://drive.google.com/file/d/1tzzF-mkvSoc1kjwm3SdOsgMr1qwNS29n/view?usp=sharing)
  - [Open the live app](https://employee-salary-management-7wwe.onrender.com/)

Please ask HR for the login credentials :)
 
Manage employee compensation, salary bands, analytics, and spreadsheet imports in one HR application.
All compensation and salary band amounts are in Indian rupees (INR).

## Run locally

Use Python 3.12, Node.js 24, and PostgreSQL 16. For a new setup, create an empty PostgreSQL database and set `DATABASE_URL` in `.env`. If you already have the portable Windows PostgreSQL installation under `%LOCALAPPDATA%\EmployeeSalaryManagement`, set `LOCAL_POSTGRES=true` in `.env`. The backend uses the project's database URL and starts that local instance when needed.

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e './backend[test]'
.\.venv\Scripts\python.exe -m app.cli init-db
npm.cmd --prefix frontend ci
```

Set the HR email and a password of at least 12 characters in `.env` before running `init-db`. It creates the tables and initial HR account. After this one-time setup, run these two commands in separate terminals from the project root.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --no-access-log
npm.cmd --prefix frontend run dev
```

The backend checks the database connection at startup. Open the [app](http://127.0.0.1:5173). The backend also serves [API documentation](http://127.0.0.1:8000/docs).

## Seed the demo

Point `DATABASE_URL` at an empty demo database and run `init-db` as above. Then run this command from the repository root.

```powershell
.\.venv\Scripts\python.exe -m app.cli seed-demo
```

The command loads the [10,000-employee workbook](examples/synthetic-employees-10000.xlsx) and creates synthetic salary bands for each country and grade represented in the workbook. Run it after `init-db` and before adding organization data. If that database was already seeded by this command, rerunning it exits without applying any changes.

Sign in and open **Analytics → Band health** to see the seeded bands and pay exceptions. To demo spreadsheet validation separately, preview the [sample workbook with errors](examples/import-test-150-with-errors.xlsx) under **Import & export**.

## Tests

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

## Deploy on Render

Create a [Render Blueprint](https://dashboard.render.com/blueprints) from this repository’s `main` branch. The root [render.yaml](render.yaml) defines one web service for the React build and FastAPI plus a private PostgreSQL connection. When prompted, set `HR_EMAIL` to the demo account’s email and choose a unique `HR_PASSWORD` of at least 12 characters.

The service initializes and seeds its database on first start. Subsequent starts reuse the existing seed. After the deploy becomes healthy, sign in at the service URL and open **Analytics → Band health** to verify coverage of 10,000 synthetic employees. Render’s [free Postgres plan](https://render.com/docs/free#free-postgres) expires after 30 days.

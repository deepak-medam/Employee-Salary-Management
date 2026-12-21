# Employee Salary Management — Architecture and Data Design

## 1. Architectural approach

I chose a modular monolith with PostgreSQL because compensation changes, employment history and bulk spreadsheet imports need strong consistency. A single database transaction makes those guarantees substantially easier to implement and test than distributing the same workflow across multiple services.

The React and TypeScript frontend is a client application. FastAPI owns authorization, validation, calculations and orchestration; SQLAlchemy and Psycopg provide database access and Alembic manages migrations. PostgreSQL remains the authoritative data source for both operational records and analytics.

![Architecture Diagram](B:\Employee-Salary-Management\docs\images\arch_diagram.png)


The worker runs the same Python application code in a separate process. It handles potentially long-running spreadsheet validation and confirmed imports using a small, durable database-backed job queue. There is no additional message broker, cache or independent microservice. Local development uses Docker Compose; production uses HTTPS, a persistent PostgreSQL database, and a same-origin frontend/API deployment.

### Boundaries

- **Employees and organization:** stable identity, effective-dated assignments and employment status, reference data.
- **Compensation:** annualized component calculations, immutable salary versions, salary-band resolution and dated rates.
- **Analytics:** one shared as-of query used by cards, charts, tables, drill-downs and exports.
- **Imports:** mapping, normalization, staging, validation, impact previews, transactional application and reconciliation.
- **Authentication and audit:** authorized access, secure sessions, traceable changes and operational logging.

The API and import worker reuse the same domain validation and compensation services. Imports are not a second path that bypasses business rules. The browser never calculates authoritative monetary amounts or retrieves the entire workforce for every view.

## 2. Excel onboarding is an essential workflow

### Design refinement

The assessment does not include ACME's actual Excel files. It would be risky to assume they match a prescribed template or already contain a complete compensation breakdown.

In addition to standard templates, I propose **guided mapping of existing Excel columns and controlled onboarding of incomplete legacy data**. This is a deliberate refinement of the original template-only migration plan. It avoids requiring HR to manually reformat thousands of rows. It is not a general spreadsheet transformation engine: the import mode and canonical fields are defined by the application, and ambiguous meanings must be confirmed by HR.

A production database starts empty, with only essential configuration. Synthetic demo employees live in a separate demo/test database; they must never be mixed with an actual customer migration.

### The onboarding journey

![Onboarding Flow](B:\Employee-Salary-Management\docs\images\onboarding_flow.png)

1. **Upload:** Accept Excel files (.xlsx) and CSV. Allow selection of the relevant worksheet and header row; ignore explicitly skipped title/footer rows rather than silently dropping data. Show sample rows.
2. **Map:** Suggest known header aliases (e.g., Staff ID → Employee ID, Division → Department). HR can map actual headers to the canonical fields or mark irrelevant columns as ignored. Require one unambiguous meaning per mapped field. Save the approved mapping as a reusable profile without storing salary values in the profile.
3. **Set context:** Confirm the salary basis (base, fixed cash, target cash or full CTC), frequency, currency, date convention, source snapshot date and explicit per-sheet defaults where appropriate. A value such as "Salary" or "10/11/2025" is never silently interpreted.
4. **Validate:** Check IDs, duplicates, references, dates, amounts, status, currency and effective-date conflicts against live data. Normalize controlled aliases and offer a reviewed list of new departments, titles and grades to create; configure unsupported countries/currencies/rates explicitly.
5. **Review:** Show valid, invalid and warning counts, sample rows, unresolved records, employee counts, proposed salary changes and local-currency totals. Each error identifies the source file, worksheet, row, field and required correction. HR can fix or re-upload data without altering production records.
6. **Confirm:** Require acknowledgement of important warnings and show the exact scope of the changes. Recheck the preview against current data before applying it.
7. **Reconcile:** After successful commit, show the committed row count, new and updated employees, imported historical records, compensation totals on comparable bases and coverage. Offer drill-down into affected employees and open the analytics dashboard.

### Import modes and sequencing

- **Initial onboarding:** create employees and their available assignment/status and baseline compensation in one row when the source has those fields. Support separate master-list, assignment/status and compensation sheets via explicit sequential batches when data is split. A roster-only import is valid; employees missing salary data are clearly flagged.
- **Employee details:** update known employee IDs; never match on name alone or implicitly create new employees.
- **Assignment/status history:** create immutable dated records for existing employees.
- **Compensation revisions/history:** create complete dated versions for normal bulk revisions; use the explicitly authorized legacy migration mode for incomplete source history.

Import one confirmed file/selected sheet/mode per batch, up to 10,000 data rows; a multi-sheet or multi-file onboarding project can have multiple ordered batches. The wizard tracks the sequence (identity and references before dependent records) and does not imply that the entire migration is complete merely because one sheet succeeded. Each batch is individually all-or-nothing.

### Handling real-world spreadsheet data

- Preserve exact employee IDs as strings, including leading zeros. If no reliable identifier exists, HR must explicitly supply or establish a stable ID mapping; names are not unique identifiers.
- Support Excel date cells and CSV date strings with explicit format choices for ambiguous dates; do not assume joining dates, salary-effective dates or historical status. If only a current snapshot is available, use its expressly confirmed snapshot date for the first known assignment/status or salary version.
- Support ordinary numeric cells, currency-formatted text and common locale separators when the locale and currency are unambiguous or explicitly selected. Convert via Decimal; reject mixed or ambiguous formats rather than guessing.
- Inspect formulas and cached values separately. Import literal values by default. Formula cells may use their cached numeric value only after HR acknowledges that it may be stale; no formula execution, external link fetching or recalculation. Missing/invalid caches require Excel recalculation and save or a values-only export.
- Reject malformed, password-protected or unsupported files with actionable guidance. Legacy .xls, macros and arbitrary transformations are excluded; users can save to .xlsx/CSV.
- Preserve unknown values as unknown. Explicitly confirmed non-applicable components may be zero. Exports and downloadable error reports encode text defensively against spreadsheet formula injection; offer typed-text XLSX exports as the safer default, with sanitized CSV as an alternative.

### Legacy data without a full CTC breakdown

A standard manual revision requires a complete package. An explicitly confirmed onboarding/history record can instead preserve known salary components and separately supplied aggregate values with their declared meaning.

For example, a sheet containing a monthly full CTC of INR 100,000 but no component breakdown can yield a reported annual CTC of INR 1,200,000 once HR confirms the basis, currency, frequency and effective date. The imported record is labeled **Reported CTC — breakdown unavailable**. Base salary and component analytics do not use invented numbers. A generic amount whose basis is not known is not included in any compensation metric until resolved.

If provided components and the reported total disagree beyond an explicitly documented rounding tolerance (default one currency minor unit), the preview blocks the record until corrected. If a reported subtotal is the only known amount, it may support that subtotal's metric but is never added a second time. Known amounts cannot exceed a compatible reported total, and available aggregate totals must be monotonic (base ≤ fixed cash ≤ target cash ≤ CTC).

This keeps ACME's existing data usable while clearly separating confirmed amounts, calculated values and missing information. Historical gaps remain gaps; a later complete revision supersedes the applicable legacy package without deleting it.

### Reconciliation and migration completion

For each batch, preserve a summary of source counts, the accepted row count, created/changed/unchanged employees and version counts. Reconcile known comparable annual amounts by local currency and basis. For effective-dated updates, compare like-for-like current snapshots before and after; never sum all historical salary rows as though they are current expenditure.

Show coverage for known employment status, organizational dimensions, each pay measure and required FX. Provide a post-import checklist: inspect sample employee profiles, confirm the current roster count and local totals relative to Excel, resolve missing rates/required configuration, and review the history coverage. Once committed, the authoritative records are immediately queryable; no separate data warehouse or manual report refresh is needed. Incomplete records must not masquerade as full CTC or zero pay.

## 3. Import durability and integrity

The upload is parsed in the worker using openpyxl (read-only, external links disabled) or Python's CSV reader. Use strict size, decompression, sheet, row and column limits and an XML-safe parser; never execute formulas or macros. Proposed initial limits are 15 MiB compressed input, 150 MiB expanded XLSX content and 10,000 data rows per batch, subject to representative testing. Reject suspicious archives and malformed data. Temporary files and staged salary data are private and never served as public assets.

The worker stores short-lived raw uploads and normalized staging rows in PostgreSQL (bounded binary/JSON fields) so a separate worker can access them without a shared filesystem or object-storage service. Purge transient data on commit, cancellation or expiry (initially 24 hours after inactivity); retain only necessary provenance and batch summaries. Database backup retention must also be considered. Ordinary application logs must not contain spreadsheet content or salary amounts.

- Validate against a consistent database snapshot and capture its data revision; do not hold locks while HR reviews.
- On confirmation, enqueue one commit job for the immutable preview revision. Use an idempotency key and unique job identity. A repeated confirmation returns the existing job/result.
- Lock the batch and organization revision; recheck the approved mapping, data revision, uniqueness, references and effective dates. Every change relevant to a preview increments the organization revision in the same transaction. Reject stale previews and require revalidation.
- Write reference additions approved by HR, employee/dated versions, audit entries and the final committed batch receipt in one PostgreSQL transaction.
- A rank/order conflict, constraint error or worker interruption before commit rolls back the entire batch. A lost response after commit does not create a second revision: status by batch ID returns the committed receipt.
- Queue jobs have status, bounded attempts and a recoverable worker lease; abandoned jobs can be resumed safely. Retry transient failures only, not invalid data. The database transaction, not a UI progress bar, is the guarantee of atomicity.

A matching uploaded-file hash can identify a repeated source, but only stable employee/version keys and explicit operation/correction semantics determine whether a row represents a new valid change. Do not infer updates from a matching name or blindly upsert a duplicate ID.

## 4. Relational data model

The design uses stable master identifiers and effective-dated snapshots. Compensation, assignment, status, rate and band history are resolved independently. No current-salary column is overwritten on the employee table.

![Data Model](B:\Employee-Salary-Management\docs\images\data_model.png)

### Identity and configuration

| Table | Key fields and purpose |
|---|---|
| users | id, unique email, password_hash, active, timestamps; one HR-manager role |
| sessions | hashed opaque session token, user_id, expiration, revocation |
| currencies | ISO currency code, name, minor-unit precision, active |
| countries | ISO country code, name, default currency_code, active |
| departments, job_titles, job_grades | stable id, unique canonical code, name, active; grade can include sort order |
| organization_settings | singleton ID, default reporting currency, data_revision, FX stale-warning threshold |
| employees | internal ID, immutable unique employee_code (text), full_name, optional work_email, joining_date, source/migration metadata, timestamps and edit version |

Employee joining date is mandatory for normal creation. During confirmed legacy onboarding it may be unavailable; do not invent it. Known joining date limits applicable histories. A nullable legacy joining date is displayed as unknown. All reference IDs are stable; historically used configuration is not deleted. A country change does not automatically convert contractual salary currency.

### Effective-dated records

Each version contains an internal ID, parent key, effective_date (calendar date), revision_no, reason, recorded_at (UTC), recorded_by and nullable import_batch_id. Unique(parent key, effective_date, revision_no) prevents duplicate versions. Same-date corrections require explicit intent, a reason and a new revision; ordinary writes do not overwrite an earlier row. Record currency/source metadata where relevant. Restrict new effective dates to today or earlier and no earlier than the employee's known joining date.

| Table | Record-specific fields |
|---|---|
| employee_assignment_versions | employee_id, country_code, department_id, job_title_id, grade_id. Full assignment snapshot; unknown dimensions permitted only in confirmed legacy migration |
| employee_status_versions | employee_id, status (active / archived). Initial known status may begin at a confirmed migration snapshot |
| compensation_versions | employee_id, currency_code, frequency, original base_amount and fixed_allowance_amount, annual_variable, annual_employer_contributions, annual_benefits, annual_equity, equity valuation note/date, source kind (standard / legacy), optional confirmed reported annual fixed-cash, target-cash and CTC totals, source provenance |
| fx_rate_versions | currency_code, positive USD-per-unit rate, source, effective_date, revision; USD is always 1 |
| salary_bands | logical ID, country_code, grade_id, optional job_title_id; unique exact-title scope and unique default scope separately |
| salary_band_versions | band_id, effective_date, revision, currency_code, comparison_basis (base or CTC), minimum, midpoint, maximum, active/retired status |
| audit_events | id, actor, entity type/id, action, timestamp, reason, changed field/version references, import_batch_id when applicable |

Use fixed-precision NUMERIC for compensation (proposed NUMERIC(24,4)) and FX rates (NUMERIC(28,12)); validate excess input precision rather than silently truncating. Annual amounts are derived from the source frequency and component amounts. Normal records require positive base, nonnegative and explicit remaining components. Legacy records may have null components with a validated reported measure and explicit provenance. Prefer calculated totals when all necessary inputs are known; otherwise use a comparable confirmed subtotal and derive only what can be derived from known values. Disclose whether a result is calculated, partly reported, or unavailable. Reconcile any overlapping reported subtotal/total against calculable values.

Salary band range must satisfy 0 < minimum < midpoint < maximum. Prevent duplicate logical scopes with two unique indexes (one where title IS NULL, another where title IS NOT NULL). Resolve active exact-title band before active country/grade default as of the report date. Compare like bases in band currency; min/max inclusive; missing pay or FX = unavailable; no band = unassigned. Out-of-band warnings are advisory.

### Import staging and job control

| Table | Key fields and purpose |
|---|---|
| import_batches | UUID, actor, mode, status, source name/hash, snapshot date, mapping/defaults JSON, preview revision ID/data_revision, summaries, expiry, confirmed/committed timestamps |
| import_blobs | batch_id, bounded input bytes, expiry; temporary upload |
| import_rows | batch_id, source sheet and row number, normalized draft JSON, expected logical key, warnings/errors, validation state; temporary and access-controlled |
| import_jobs | UUID, batch_id, operation (parse/validate/commit), preview revision, status, lease token/expiry, attempts, progress, timestamps; unique commit job per confirmed preview |
| import_mapping_profiles | mode, reusable approved header and format mapping, creator/timestamps; no salary values |

Audit events, batch receipts and authoritative version provenance outlive staging cleanup. Foreign keys bind records to valid reference data and actors. Use database constraints for uniqueness, nonnegative money, allowed states and valid ranges; validate cross-record dates and business rules in transaction services. Normal and imported writes share these services.

### Analytics query strategy

For any as-of date D, select the latest effective_date ≤ D and then largest revision_no on that date per parent. Use SQL window ranking or indexed lateral queries, never a join that multiplies employee rows. Resolve status first, then organizational assignment, compensation, rates and band. An employee counts at most once; a known archived employee is excluded for that date. Missing assignment/status/amounts/rates are reported as coverage diagnostics, not fabricated values. A current or historical export uses exactly the same filtered population.

Use USD as a stable FX anchor, not a mandatory reporting currency. Local amount in currency C converted to reporting currency R at date D is local amount × rate(C,D) ÷ rate(R,D); same currency needs no rate. Show rate effective dates. Never take a later rate to fill a historical gap.

For a monthly/yearly trend, construct the selected period-end dates (plus the selected end date if partial) and evaluate the as-of relation at each point. These are annualized snapshots. Group across organizational dimensions and aggregate the covered employee-level measure in PostgreSQL; do not average department averages. Implement median/percentile by ordered numeric values and documented decimal interpolation, rather than converting money to floating point for authoritative calculations. Use one read-consistent query/transaction for related metrics in a single report.

### Indexes and consistency

- Unique employee_code and canonical reference codes; search normalized IDs/names.
- Composite descending history indexes (employee_id, effective_date DESC, revision_no DESC) on assignment, status and compensation tables; equivalent indexes for band_id and currency_code histories.
- Index foreign keys and frequently filtered assignment columns after inspecting actual query plans.
- Import jobs indexed by runnable status/lease; staging rows keyed by batch and source row; audit events indexed by entity and descending timestamp.
- Start with indexed relational queries and server-side pagination. Benchmark the reproducibly seeded database using EXPLAIN ANALYZE and realistic historical periods before introducing materialized snapshots or caching. A cache that is not invalidated after a backdated change would be worse than a slower correct report.

## 5. Verification strategy

Focus testing on failures that look like plausible salary figures, as well as errors visible in the UI.

- **Migration fixtures:** Existing-style 10,000-row workbook and CSV with renamed headers, selected sheet/header row, locale amounts/dates, leading-zero IDs, duplicates, formula caches, missing references, mixed currencies, differing frequency and one invalid final row. Verify mapping, normalization and row-level error detail.
- **Import safety:** Valid confirmation commits exact expected records and local-currency totals; a validation/commit failure produces no partial authoritative writes; stale preview rejects; duplicate confirmation, repeated source and worker interruption are safe. An empty customer database is distinct from a seeded demonstration.
- **Coverage:** Import a legacy confirmed CTC-only record. CTC is available, breakdown/base-dependent statistics and bands are unavailable; compare with fully known fixtures. Missing historical FX/assignment/status creates explicit coverage diagnostics.
- **Temporal rules:** Verify a department transfer and later salary increment at dates before, between and after each event, archive/restore, same-date correction, band override/retirement and dated FX. Re-run aggregates and drill-downs after backdated changes.
- **Calculations:** Use Decimal fixtures for annualization, component totals, currency conversion, total reconciliation, median/percentiles and inclusive band boundaries.
- **Security:** Reject unauthenticated access, unauthorized batch/status/export access, oversized/malformed uploads and unsafe spreadsheet content; verify sensitive values are absent from general logs.
- **Performance:** Benchmark the 10,000-row import and representative current and historical analytics (including multi-year trend). Record elapsed time and query plans. Run deterministic unit tests, integration tests against PostgreSQL and focused end-to-end HR journeys.

This verification strategy is to make sure the importing experience of current data is smooth and reliable, while also ensuring that historical data is accurately represented and accessible for analysis. Depending on the actual data and the complexity the mapping choices could vary.
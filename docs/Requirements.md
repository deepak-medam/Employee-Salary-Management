# Employee Salary Management

## Goal
Replace ACME's Excel-based compensation workflow for 10,000 employees across multiple countries with a secure, centralized web application. Enable HR to maintain accurate compensation records and independently answer current and historical questions about organizational pay.

## Scope and features
- **Employees:** Create, edit, view, archive and restore records; search, sort, paginate and filter. Preserve effective-dated organizational assignments and employment status.
- **Full CTC management:** Manage annualized base pay, fixed allowances, target variable pay, employer contributions, benefits and annualized equity value. Record dated revisions and reasons; preserve historical compensation.
- **Dashboard and analytics:** Analyze current and historical headcount, total annual CTC, component mix, salary distributions, averages, medians and percentiles. Compare countries, departments, roles and grades; explore as-of dates and period-end trends; drill down and export.
- **Global currencies:** Preserve local salary amounts; configure a common reporting currency and dated, manually maintained exchange rates for consistent current and historical comparisons.
- **Salary bands:** Define effective-dated minimum, midpoint and maximum by country, grade and optional role. Compare matching base-pay or CTC amounts; identify below-, within- and above-band employees.
- **Excel migration and updates:** Import Excel/CSV employee records, historical compensation, employee updates and bulk salary revisions using templates, validation, impact preview and atomic confirmation. Export filtered data and reports.
- **Security and administration:** Authenticate one HR-manager role, protect sensitive operations, configure organizational reference data and currencies, and maintain an auditable change history.

## Deliberately excluded
- **Payroll and statutory calculations:** Payroll, tax/deduction calculations, payslips and actual payment accounting are outside compensation management.
- **Broader HRMS:** Recruitment, attendance, leave and performance management are outside the HR manager's immediate need.
- **Advanced workflows and access:** Multi-level approvals, review cycles, budget planning, enterprise SSO and complex permission hierarchies are deferred.
- **Equity, benefits and benchmarking:** HR supplies benefit costs and annualized equity values; equity grant administration, vesting, independent valuation and market benchmarking are excluded.
- **Scheduling and integrations:** Future-dated scheduling, live FX integrations and third-party HRMS integrations are unnecessary for this release.
- **AI assistant and recommendations:** Deterministic analytics address the problem; AI assistant integration is possible.

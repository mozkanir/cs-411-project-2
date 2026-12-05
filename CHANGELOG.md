# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **Phase 0 – Project skeleton**
  - Back-end project in `backend/`, managed with uv (Python 3.12): `pyproject.toml`, `uv.lock`, and a generated `requirements.txt` for installing with pip.
  - `config.yaml` with business rules and validated defaults: 8-hour working day; Annual (14 days), Sick (10 days) and Unpaid leave; income tax and social security rates (NFR-MOD-01, AD-7).
  - Shared database layer with SQLAlchemy: common `Base` model with `id` and timestamps, one session per request, foreign keys enforced on SQLite.
  - Central error handling: domain errors (`NotFound`, `Conflict`, `PermissionDenied`, …) are returned as consistent JSON responses.
  - In-process event bus with isolated subscriber failures (AD-4).
  - Health-check endpoint `GET /api/health`, returning 503 when the database is unreachable (NFR-REL-02).
  - FastAPI application factory; the static front end in `frontend/` is served at `/` (AD-8).
  - Placeholder front-end page that shows the API status.
  - Test setup with pytest and an in-memory SQLite database; tests for configuration, event bus and health check.
- **Phase 1 – Platform**
  - Users with one or more roles (`employee`, `manager`, `hr`, `recruiter`, `payroll`, `executive`, `candidate`, `admin`); a bootstrap administrator is created on first start (FR-PLT-04).
  - Sign-in, sign-out and candidate self-registration under `/api/auth` (FR-PLT-01). Passwords are stored as bcrypt hashes (NFR-SEC-01); sessions are signed JWTs that expire after 60 minutes (NFR-SEC-03) and live in an `httpOnly`, `SameSite=Strict` cookie (NFR-SEC-04).
  - `get_current_user` and `require_role(...)` dependencies that protect every endpoint (AD-6, NFR-SEC-02).
  - Password change for users and password reset by administrators (FR-PLT-03).
  - User administration API under `/api/users`: create, search, edit roles, deactivate and reactivate (FR-PLT-04).
  - Audit log of sign-ins, failed sign-ins and account changes, searchable by administrators under `/api/audit` (FR-PLT-05).
  - In-app notifications under `/api/notifications`, created by event handlers for `user.created` and `user.password_reset` (FR-PLT-06, AD-4).
  - Privacy helpers: `EncryptedString` column type for encryption at rest and `mask()` for masking (NFR-PRV-01, NFR-PRV-03), ready for Core HR.
  - Shared pagination (`Page`, `page_params`) for list endpoints.
  - Front-end design system (`frontend/assets/css/app.css`), API client and formatting helpers (`api.js`), and an application shell with a role-based menu, top bar and toasts (`shell.js`, FR-PLT-02).
  - Pages: sign-in and candidate registration, home dashboard, account and password change, notifications, user administration and audit log.
  - Tests for all platform requirements, plus architecture tests that check every endpoint rejects anonymous requests (NFR-SEC-02) and that modules do not import each other's repositories or models (AD-3).
  - `.claude/launch.json` to start the back end from the desktop app.
- **Phase 2 – Organization**
  - Departments with an optional parent department, and positions with a grade and a planned headcount, under `/api/departments` and `/api/positions` (FR-CORE-04).
  - Rules: department names and codes are unique; position titles are unique within a department; a department cannot be moved under itself or its sub-departments; a department with sub-departments or positions cannot be deleted; a filled position cannot be deleted. All changes are audited.
  - Organization chart endpoint `GET /api/departments/tree` with positions and seats per department (FR-CORE-05).
  - Headcount report `GET /api/organization/headcount`: planned, filled and open seats per department, and the list of open positions (FR-CORE-06). Filled seats stay 0 until employees are added in Phase 3.
  - Access: all internal roles can read the organization; only HR can change it; the headcount report is for HR and executives. Candidates have no access.
  - `INTERNAL_ROLES` in `app/platform/roles.py`.
  - Organization page (`frontend/organization.html`) with the chart, department details, positions and a Headcount tab; a new "Company" section in the menu.
  - Tests for FR-CORE-04…06.
- **Phase 3 – Employees / HRIS**
  - Employee records under `/api/employees`: hire, search, view, edit and end employment (FR-CORE-01). Hiring creates a sign-in account with a one-time temporary password, or reuses the existing account with the same email (for example a hired candidate) and adds the `employee` role. The department is taken from the position, and a position cannot hold more people than its planned headcount.
  - Contracts with type, dates and monthly salary; a new contract ends the previous one. Job history is recorded automatically when the position, department or manager changes (FR-CORE-02).
  - Qualifications (education, certificates) and personnel document upload and download (PDF, images, Word; up to 10 MB). Files are stored under random names in `backend/uploads/` (FR-CORE-03).
  - Managers and the people organization chart `GET /api/employees/org-chart`; reporting lines cannot loop (FR-CORE-05).
  - Privacy: National ID, IBAN and salary are encrypted at rest (NFR-PRV-01); profiles show them masked, and the full values, contracts and document downloads are audited (NFR-PRV-02, NFR-PRV-03). HR and payroll see all employees; others see only their own record and their direct reports; managers do not see their reports' sensitive data, salaries or documents (NFR-PRV-04).
  - Events `employee.hired`, `employee.manager_changed` and `employee.terminated`: managers are notified, and the account of a former employee is deactivated by a subscriber in the users module (AD-4).
  - Headcount now counts active employees; positions and departments used in employee records cannot be deleted (FR-CORE-06).
  - Pages: People list with hiring (`employees.html`), employee profile with job history, contracts, qualifications and documents (`employee.html`, also "My profile"), and a People tab with reporting lines on the Organization page.
  - `python-multipart` dependency for uploads; `uploads_dir` and `max_upload_mb` in `config.yaml`.
  - Tests for FR-CORE-01…03, FR-CORE-05 and NFR-PRV-01…04.
- **Phase 4 – Time, Attendance & Leave**
  - Daily check-in and check-out under `/api/attendance`; worked hours and overtime above the standard working day from `config.yaml`; monthly attendance reports for the employee, their manager, HR and payroll; HR can add or fix a day, and every fix is audited (FR-CORE-07).
  - Leave types under `/api/leave/types`, created from `config.yaml` on first start (Annual 14, Sick 10, Unpaid) and managed by HR (FR-CORE-09, NFR-MOD-01).
  - Work arrangement per employee (on-site, remote, hybrid, flexible hours), set by HR under `/api/work-arrangements` (FR-CORE-09).
  - Leave requests counted in working days, with balances calculated from entitlement, approved and pending days. Requests above the balance, overlapping requests and weekend-only requests are rejected; unpaid leave has no limit. The manager, or HR, approves or rejects; nobody decides on their own request; pending or future approved leave can be cancelled (FR-CORE-08).
  - Events `leave.requested`, `leave.approved` and `leave.rejected` notify the manager and the employee (AD-4).
  - `overtime_hours` and `unpaid_leave_days` for the payroll run in Phase 5.
  - Pages: "Time & leave" for employees (check-in clock, balances, attendance, requests) and "Leave & attendance" for managers, HR and payroll (approvals, attendance reports and fixes, leave types). The employee profile shows the work arrangement.
  - Tests for FR-CORE-07…09 and the configurable working day.
- Project documentation in `docs/`: stakeholders, quality attributes, requirements and architecture.
- **Phase 5 – Payroll**
  - Salary components per employee under `/api/payroll/components`: bonuses, benefits and deductions, paid every month or in one month only. Amounts are encrypted at rest and not written to the audit log (FR-CORE-10, NFR-PRV-01).
  - Monthly payroll runs under `/api/payroll/runs` (FR-CORE-11). A run pays everyone who worked in the month and has a contract: the base salary is prorated by hire, termination and contract dates; overtime from attendance is paid at the configured multiplier; approved unpaid leave is deducted; income tax and social security use the rates in `config.yaml`, copied onto the run. Employees without a contract are skipped and listed as warnings.
  - The calculation is a pure function in `app/core_hr/payroll/calculator.py`. All data for a run is loaded in a few bulk queries (NFR-PERF-02).
  - Creating, recalculating and approving a run each happen in one transaction: if anything fails, nothing is saved (NFR-REL-01). One run per month; future months are refused. A draft can be recalculated or deleted; an approved run is locked.
  - Approving a run publishes `payroll.approved`, and every employee gets a "Your payslip is ready" notification.
  - Payslips (FR-CORE-12): payroll sees every payslip; an employee sees their own only after approval, under `/api/payroll/payslips/me` and `/api/payroll/payslips/{id}`. Payslip amounts are encrypted at rest; payroll views and exports are audited (NFR-PRV-02).
  - Statutory report: `GET /api/payroll/runs/{id}/statutory.csv` with income tax and social security per employee and a total row.
  - `EncryptedDecimal` column type in `app/platform/privacy.py`.
  - Pages: `payroll.html` (runs, run detail with totals, warnings, approve, recalculate, delete and CSV export; salary components), `payslip.html` (print-friendly payslip) and `payslips.html` (My payslips). A new "Pay" section in the menu.
  - Tests for the calculator, components, runs, locking, rollback on failure, payslip visibility, the statutory report and encryption at rest.
- **Phase 6 – Employee & Manager Self-Service**
  - `PATCH /api/employees/me`: employees update their own phone, address and IBAN; other fields are ignored. The change is audited, IBAN values are never logged, and the IBAN stays encrypted (FR-CORE-13). The profile page has an "Edit my details" button for this.
  - General HR requests under `/api/hr-requests` (FR-CORE-14): employment or salary certificate, document update, personal data change, or other. Status flow: open → in progress → completed or rejected (a rejection needs a reason). Employees see only their own requests and can cancel one that HR has not started; HR sees every request but cannot handle their own. Events `hr_request.submitted` (every HR user is notified) and `hr_request.resolved` (the employee is notified).
  - My team: `GET /api/team` returns the direct reports with today's attendance, work arrangement, leave today and pending leave requests (FR-CORE-15). Anyone with direct reports sees their team.
  - Pages: `requests.html` (my requests, and an Inbox tab for HR) and `team.html` (today's figures, leave requests to decide, team members). Menu links "My team" and "HR requests".
  - Tests for self-service updates, HR requests and the team view.
  - Attendance correction requests: the employee gives the day and the correct check-in and check-out times; HR opens that person's month on the attendance page with one click and fixes the day there (FR-CORE-07, FR-CORE-14).
- **Phase 7 – Completion**
  - Demo data generator `app/seed.py` (`uv run python -m app.seed`): a company of 300 employees (configurable) in 10 departments with a CEO, department heads and reporting lines, former employees, contracts with raises, job history, work arrangements, last month's attendance with overtime, approved, unpaid and pending leave, salary components, open HR requests and an approved payroll run. Demo accounts for every role use the password `demo12345`. The script refuses to write to a database that already has employees.
  - Performance tests `tests/test_performance.py` with 5,000 employees and about 100,000 attendance records: employee list, search and filters each answer within 1 second (NFR-PERF-01; about 0.05 s each), and a monthly payroll run finishes within 30 seconds (NFR-PERF-02; about 5 s with approval). They have the `perf` marker; `uv run pytest -m "not perf"` skips them.
  - `README.md` with the repository layout, how to run the system with uv or pip, demo data, configuration and tests.
  - Entity-relationship diagram of the platform and Module 1 in `docs/architecture.md` (section 3.6, Data Model style).

### Fixed
- Searching people ignores case and Turkish letters ("celik", "çelik" and "ÇELİK" all find "Çelik"), and lists sort Ç, Ö, Ş, … with their base letter instead of after Z. SQLite's `lower()` only handles ASCII, so a `fold()` SQL function is registered on every connection and used by the employee, user and payslip searches.
- The person picker shows up to 20 matches with a "N more" hint, so a common first name no longer hides people, and its list is no longer cut off by the card around it.
- Static front-end files are sent with `Cache-Control: no-cache`, so browsers use a new version of a page, script or style sheet right away.

### Changed
- Install view in `docs/architecture.md` now lists the uv files and `CHANGELOG.md`.
- AD-5 in `docs/architecture.md`: the front end uses its own design system instead of Bootstrap.
- Timestamps are always returned in UTC with time zone information.
- `frontend/index.html` is now the home dashboard instead of the API status placeholder.
- The segmented tab style (`.seg-tabs`) moved from the notifications page to the shared design system.
- Menu links can now be limited to roles, not only menu sections.
- `api.js` sends `FormData` bodies as multipart uploads.
- Tests write uploaded files to a temporary folder.
- The event table in `docs/architecture.md` lists the new employee events and subscribers.
- Core HR tests share a `team` fixture (HR, a manager, a direct report and a colleague).
- Employees, attendance and leave services offer bulk queries for payroll: who was employed in a period, contracts in a period, overtime and unpaid leave days per employee.
- The event table in `docs/architecture.md` lists `payroll.approved`.
- Print styles in the design system hide the menu and top bar.
- The event table in `docs/architecture.md` lists the HR request events.
- The attendance tab of `leave.html` can be opened for a person and month with `?employee=<id>&month=YYYY-MM`.

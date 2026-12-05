# HRM – Human Resource Management System

CS411 Software Architecture, Project #2 (Bilkent University).

This repository contains the **platform** (users, roles, sign-in, audit log, notifications)
**Module 1 – Core HR** (organization, employees, attendance, leave, payroll and
self-service) and **Module 2 – Talent** (competencies, recruitment, onboarding, performance, learning and career). Modules 3–4
are built by the other team members on top of the same platform.

The system is a **modular monolith** (AD-1): a Python REST API in `backend/` and a static
web front end in `frontend/` that only talks to the API (AD-8). See
[docs/architecture.md](docs/architecture.md) for the architectural views and decisions.

## Repository layout

```
├── README.md                 this file
├── CHANGELOG.md              what changed in each development phase
├── docs/
│   ├── requirements.md       functional and non-functional requirements (FR-…, NFR-…)
│   ├── architecture.md       architectural views, decisions (AD-…) and the ER diagram (section 3.6)
│   ├── quality_attributes.md
│   └── stakeholders.md
├── backend/                  REST API (FastAPI + SQLAlchemy + SQLite)
│   ├── config.yaml           business rules: working hours, leave types, tax rates (NFR-MOD-01)
│   ├── pyproject.toml        dependencies (uv); requirements.txt is the pip equivalent
│   ├── app/
│   │   ├── main.py           application factory: routers, event subscriptions, static front end
│   │   ├── config.py, database.py, errors.py, pagination.py
│   │   ├── seed.py           demo data generator
│   │   ├── platform/         auth, users, audit, notifications, events, privacy, health
│   │   ├── core_hr/          Module 1
│   │   │   ├── organization/ departments and positions
│   │   │   ├── employees/    records, contracts, job history, qualifications, documents
│   │   │   ├── attendance/   check-in/out, corrections, work arrangements
│   │   │   ├── leave/        leave types, balances, requests
│   │   │   ├── payroll/      salary components, payroll runs, payslips, statutory report
│   │   │   ├── requests/     general HR requests
│   │   │   └── team/         the manager's team view
│   │   └── talent/           Module 2 (see docs/talent_interface.md)
│   │       ├── competencies/ competency catalog, required and assessed levels
│   │       ├── recruitment/  requisitions, postings, careers page, applications, interviews, hiring
│   │       ├── onboarding/   onboarding and offboarding checklists (event subscriber)
│   │       ├── performance/  review cycles, goals, appraisals, 360° and continuous feedback
│   │       ├── learning/     trainings, enrollments, skill gaps and recommendations
│   │       └── career/       career paths, 9-box talent review, succession planning
│   └── tests/                automated tests (pytest)
│       ├── platform/         platform requirements
│       ├── core_hr/          Module 1 requirements
│       ├── talent/           Module 2 requirements
│       ├── test_architecture.py   endpoint protection and module boundaries
│       └── test_performance.py    5,000-employee performance tests
└── frontend/                 HTML pages, assets/css/app.css, assets/js (Alpine.js)
```

Every business module has the same layers (AD-2): `router.py` (HTTP) → `service.py`
(business rules) → `repository.py` (database queries), with `models.py` (tables) and
`schemas.py` (request and response formats). Modules use each other only through
`service.py` or events (AD-3).

## Running the system

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/) (or pip, see below).

```
cd backend
uv sync
uv run uvicorn app.main:app --reload
```

Open <http://localhost:8000>. On the first start the database `backend/hrm.db` is created
with one administrator: `admin@hrm.local` / `admin12345`. The API documentation is at
<http://localhost:8000/docs>.

Without uv:

```
cd backend
python -m venv .venv
.venv\Scripts\activate          (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### Demo data

To try the system with a realistic company (300 employees with contracts, attendance,
leave, salary components, HR requests and an approved payroll run), seed an **empty**
database. The script refuses to write to a database that already has employees.

```
cd backend
uv run python -m app.seed --database sqlite:///./demo.db
```

To start the server on that database, set `database_url: "sqlite:///./demo.db"` in
`config.yaml` (or seed the default `hrm.db` before the first start). All demo accounts use
the password `demo12345`:

| Account | Roles | Person |
|---|---|---|
| `hr@hrm.demo` | employee, HR, manager | Head of People & Culture |
| `manager@hrm.demo` | employee, manager | Head of Backend |
| `payroll@hrm.demo` | employee, payroll | Payroll Specialist |
| `employee@hrm.demo` | employee | Backend Developer, reports to the manager above |
| `executive@hrm.demo` | employee, executive, manager | Chief Executive Officer |
| `recruiter@hrm.demo` | employee, recruiter | Recruiter |
| `admin@hrm.local` | admin (password `admin12345`) | System administrator |
| `candidate@hrm.demo` | candidate | External job applicant with an upcoming interview (Module 2) |

### Configuration

Business rules live in `backend/config.yaml`: the standard working day, the default leave
types and their yearly entitlements, and the income tax, social security and overtime rates.
Secrets are read from environment variables: `HRM_SECRET_KEY`, `HRM_ENCRYPTION_KEY` and
`HRM_ADMIN_PASSWORD`.

## Running the tests

```
cd backend
uv run pytest                    # all tests (about 45 seconds)
uv run pytest -m "not perf"      # without the 5,000-employee performance tests
uv run pytest tests/core_hr      # one area
uv run pytest tests/talent       # Module 2
```

Test names start with the requirement they verify, e.g.
`test_fr_core_11_draft_is_recalculated_and_approved_run_is_locked` (NFR-TST-01).

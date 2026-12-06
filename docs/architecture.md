# Architecture

This section describes the high-level architecture of the HRM system, the architectural patterns it uses, and the decisions behind it. The architecture is documented with the *Views and Beyond* approach, using three view types:

| View Type | Question it answers |
|---|---|
| **Module** | How is the code divided into units, and how do they depend on each other? |
| **Component & Connector (C&C)** | Which components exist at runtime, and how do they interact? |
| **Allocation** | How is the software mapped to its environment (hardware, file system, people)? |

---

## 1. Architectural Patterns

The system combines four patterns:

| Pattern | Where it is used | Main quality attributes |
|---|---|---|
| **Modular Monolith** | The back end is one deployable application, divided into independent business modules with explicit boundaries. | Modifiability, Performance, Reliability |
| **Layered** | Inside every back-end module: router → service → repository → models. | Modifiability, Testability |
| **Multi-tier Client-Server (API-first)** | Web front end and external systems (presentation) ↔ FastAPI REST API (application) ↔ database (data).  | Interoperability, Testability, Performance |
| **Publish-Subscribe (Event-Driven)** | Back-end modules communicate business events through an in-process event bus. | Modifiability |

---

## 2. Architectural Decisions

Each decision lists the choice, its rationale, and the trade-off we accept.

### AD-1: Modular monolith instead of microservices
- **Decision:** The back end is a single application divided into modules (`platform`, `core_hr`, `talent`, `analytics`, `ai`). Each module owns its data and exposes a service interface.
- **Rationale:** Microservices would add network communication, distributed transactions and deployment complexity that a project of this size does not need. A monolith keeps calls fast (Performance) and transactions simple (Reliability). Strict module boundaries keep the code maintainable (Modifiability) and allow a module to be extracted into a separate service later if needed.
- **Trade-off:** Modules cannot be scaled or deployed independently.

### AD-2: Layered structure inside each module
- **Decision:** Every back-end module uses the same layers: `router` (HTTP API), `service` (business logic), `repository` (data access) and `models` (database entities). A layer may only use the layer directly below it.
- **Rationale:** Business rules are kept in one place and can be tested without the HTTP layer (Testability). A change in one layer, such as a new endpoint or a different database, does not affect the others (Modifiability). The same structure in every module lets team members work on each other's code easily.
- **Trade-off:** Simple operations pass through several thin layers.

### AD-3: Modules interact only through service interfaces or events
- **Decision:** A module never imports another module's repository or models. It either calls the other module's service or reacts to its events. This rule is checked by an automated test.
- **Rationale:** Modules stay loosely coupled, so the four modules can be developed in parallel by four team members (Modifiability).
- **Trade-off:** Some data must be requested through a service call instead of a direct database join.

### AD-4: In-process event bus (publish-subscribe)
- **Decision:** A small event bus in `backend/app/platform/events.py` lets modules publish events (e.g. `employee.hired`, `employee.terminated`, `leave.approved`) and subscribe to them. All subscriptions are registered in one place at application startup. A failing subscriber is logged and does not affect the publisher or other subscribers.
- **Rationale:** A publisher does not need to know its subscribers, so new behavior (notifications, onboarding workflows) can be added without changing existing modules (Modifiability). Workflow automation is naturally event-driven. An external message broker (Kafka, RabbitMQ) would add operational complexity without real benefit inside a single application. Isolating subscriber failures supports Reliability.
- **Trade-off:** Control flow is less visible in the code; registering all subscriptions in one place reduces this problem.

### AD-5: Technology stack
- **Decision:**
  - **Back end:** Python, FastAPI, SQLAlchemy (ORM), SQLite, pytest.
  - **Front end:** Static HTML pages with our own small design system (one CSS file) and Alpine.js, without a build step.
- **Rationale:**
  - **FastAPI** provides request validation and generates OpenAPI documentation automatically (Interoperability).
  - **SQLAlchemy** uses parameterized queries that prevent SQL injection (Security), supports transactions (Reliability), and makes the code independent of the database product (Modifiability).
  - **SQLite** requires no installation, which keeps setup and testing simple. In production the database can be replaced by PostgreSQL with a configuration change only.
  - **A custom design system** (`frontend/assets/css/app.css`) defines colours, typography and components such as cards, tables, forms and dialogs once, so every page looks and behaves the same (Usability). We chose it over a UI framework such as Bootstrap to give the product its own modern identity without fighting the framework's default look. **Alpine.js** is a small library included with a single `<script>` tag; it lets pages call the API and display the results with a few declarative attributes. No Node.js, npm or build tools are needed, so the code base stays mostly in Python.
  - **pytest** with an in-memory database makes tests fast and isolated (Testability).
- **Trade-off:** SQLite handles many concurrent writes poorly, and a lightweight front end offers fewer features than a full single-page application framework such as React. Both are acceptable for the scope of this product.

### AD-6: Cross-cutting security and privacy as aspects
- **Decision:** Authentication, role checks and audit logging are implemented once in the `platform` module and attached to endpoints as FastAPI dependencies (e.g. `require_role("hr")`). Sensitive fields are encrypted in the data layer.
- **Rationale:** Security and privacy rules are applied consistently across all modules and are not scattered through business logic (Security, Data Privacy). Each rule can be tested in one place.
- **Trade-off:** Developers must remember to attach the dependency to new endpoints; a test checks that every endpoint is protected.

### AD-7: Business rules in configuration
- **Decision:** Working hours, leave types and entitlements, and tax and social security rates are stored in a configuration file with default values.
- **Rationale:** HR rules change with legislation and company policy; changing them must not require code changes (Modifiability, NFR-MOD-01).
- **Trade-off:** Invalid configuration values must be validated at startup.

### AD-8: API-first back end with a separate front end
- **Decision:** The back end exposes all functionality only as a JSON REST API under `/api`. The front end is a separate set of static files in the `frontend/` directory that calls this API from the browser. The front end contains no business logic. After login, the session token is stored in an `httpOnly` cookie.
- **Rationale:**
  - The product description requires an API-first architecture. Our own front end uses exactly the same API as external systems, so every function is available to integrations (Interoperability).
  - There is only one entry point to the business logic, so security checks are written once, and automated API tests verify the same behavior that users trigger through the UI (Testability, Security).
  - The front end can be changed, replaced or deployed separately without touching the back end (Modifiability).
  - An `httpOnly` cookie cannot be read by JavaScript, which protects the token against cross-site scripting attacks (Security).
- **Trade-off:** Some JavaScript is needed to render pages from API data, and the visual rendering in the browser is not covered by the automated API tests; it is verified manually.

### AD-9: Hiring goes through the Core HR service in one transaction
- **Decision:** The talent module never writes Core HR tables. A hiring decision first updates the application and the requisition in the current database session, then calls `core_hr.employees.service.create_employee`. That function publishes `employee.hired` and commits, so the onboarding checklist created by the subscriber is saved in the same transaction. If any step fails, nothing is saved. An accepted internal application uses `update_employee` in the same way, so Core HR records the job history.
- **Rationale:** Core HR stays the single source of truth for employees and keeps its own rules (seat limits, manager loops, account creation) in one place (Modifiability, AD-3). One transaction guarantees that a hire is never half-done (Reliability, NFR-REL-03).
- **Trade-off:** The talent module depends on the order of steps inside the Core HR service (publish before commit); a test checks this behavior.

### AD-10: Onboarding and offboarding as event subscribers
- **Decision:** The onboarding sub-module subscribes to `employee.hired` and the offboarding to `employee.terminated`. It creates a checklist from the matching template, with tasks for HR, IT, the manager and the employee.
- **Rationale:** Core HR does not know that onboarding exists, so a hire made by HR directly or by a recruiter through the pipeline starts onboarding in the same way. New reactions (e.g. Module 4 workflows) can subscribe to the same events without changes to Core HR (Modifiability).
- **Trade-off:** If the subscriber fails, the hire is still saved but has no checklist (the bus isolates failures, AD-4); HR can create the checklist by hand.

### AD-11: One recruitment pipeline for external and internal candidates
- **Decision:** Internal mobility does not have its own process. An employee applies to an internal posting, and the application moves through the same stages, interviews and scorecards as an external one. Only the final step differs: a transfer instead of a new employee.
- **Rationale:** Less code and one set of rules to test (Modifiability, Testability); recruiters use one screen for all candidates (Usability).
- **Trade-off:** An application has two kinds of applicant (a candidate account or an employee), so some fields are optional.

### AD-12: A shared competency catalog owned by the talent module
- **Decision:** The talent module owns the competency catalog, the required levels per position and the assessed levels per employee. Recruitment (match score), learning (skill gaps), career paths and Module 3 (skills intelligence) all read it through `talent.competencies.service`.
- **Rationale:** One definition of a skill and its levels makes match scores, skill gaps and analytics comparable (Modifiability). Data is entered once.
- **Trade-off:** Several features depend on this sub-module, so it is built first and its interface must stay stable.

### AD-13: Screening behind a replaceable strategy
- **Decision:** The match score is calculated by a `Screener` interface. The default implementation is rule-based: it compares the applicant's skills with the position's required competency levels. Module 4 can register an AI-based screener without changes to the recruitment code (Strategy pattern).
- **Rationale:** A simple, explainable score is available now; a better one can replace it later (Modifiability). A rule-based score can be checked in tests (Testability) and explained to candidates and the Data Protection Officer (human oversight of automated decisions).
- **Trade-off:** The rule-based score only sees the skills the applicant lists, not the full CV text.

### AD-14: Pipeline stages as a state machine; privacy rules in the service layer
- **Decision:** Application stages and their allowed transitions (e.g. `hired` and `rejected` are final) are defined in configuration and checked in one service function, which records every change. Privacy rules of Module 2 are enforced in the service layer: the 3-reviewer anonymity threshold for 360° feedback, the recruiter's lack of access to salaries, and the anonymization of rejected candidates after the retention period.
- **Rationale:** Invalid transitions are impossible from any client, including external systems (Reliability, Interoperability). Rules in the service layer cannot be skipped by a new endpoint or page (Security, Data Privacy).
- **Trade-off:** Changing the stages needs a configuration change and a restart.

### AD-15: Analytics reads live data through services and keeps no copy
- **Decision:** The `analytics` module owns only the business figures (monthly revenue). Every dashboard request reads the facts it needs through bulk service functions of the other modules (`employees.workforce`, `attendance.monthly_totals`, `leave.approved_between`, `payroll.approved_costs`, `recruitment.application_facts`, …) and computes the indicators from them. Large data (attendance) is summed in the database, so a request makes about a dozen queries whatever the company size.
- **Rationale:** The dashboard is always current (an approved payroll run or a new hire shows up on the next page load) and there is a single source of truth, with no second copy of personal data to protect (Data Privacy, Reliability). Module boundaries stay intact (AD-3).
- **Trade-off:** The indicators are recalculated on every request. With aggregate queries this takes under one second for 5,000 employees (NFR-PERF-04); if the data grows further, monthly snapshots could be stored (a pipe-and-filter job, as planned for 3.2.3) without changing the API.

### AD-16: Indicator formulas as pure functions
- **Decision:** The formulas (headcount on a day, rolling turnover, absenteeism of a person-month, status against a target) live in `analytics/dashboard/kpis.py` and do not touch the database; the service only gathers data and applies the scope and privacy rules. This mirrors the payroll calculator.
- **Rationale:** Every definition can be tested with a few hand-made records and explained in one place to HR and the Data Protection Officer (Testability, Modifiability).
- **Trade-off:** The service must turn the other modules' data into the simple inputs the functions expect.

### AD-17: Privacy by aggregation and scope in the analytics service
- **Decision:** The service decides the scope from the user's roles: HR and executives see the company or a department, a manager only their reporting tree. Labor costs and revenue are shown only to HR and executives. Absence, pay, overtime and performance figures of a group smaller than `min_group_size` (default 5) are replaced by "hidden"; the response never contains a name.
- **Rationale:** Aggregated figures of a very small group would reveal one person's sick days or salary (NFR-PRV-08). Like AD-14, rules in the service cannot be skipped by a new page or an external client (Data Privacy, Security).
- **Trade-off:** Small departments see fewer figures; the threshold is configurable (NFR-MOD-03).

---

## 3. Module Views

### 3.1 Decomposition Style

The system is decomposed into a front end and a back end. The back end consists of one shared platform module and four business modules, each corresponding to a module of the product description.

```mermaid
graph TD
    APP[HRM System]
    APP --> FE[frontend]
    APP --> BE[backend]
    BE --> PLT[platform]
    BE --> CORE[core_hr]
    BE --> TAL[talent]
    BE --> ANL[analytics]
    BE --> AI[ai]

    PLT --> P1[auth] & P2[users] & P3[audit] & P4[notifications] & P5[events]
    CORE --> C1[employees] & C2[organization] & C3[attendance] & C4[payroll] & C5[ess]
    TAL --> T0[competencies] & T1[recruitment] & T2[onboarding] & T3[performance] & T4[learning] & T5[career]
    ANL --> A1[dashboard] & A2[business]
```

| Module | Responsibility |
|---|---|
| `frontend` | Web pages for all roles; calls the REST API, contains no business logic |
| `platform` | Authentication, users and roles, audit log, notifications, event bus |
| `core_hr` | Module 1 – Core HR & Workforce Administration |
| `talent` | Module 2 – Talent Acquisition & Development |
| `analytics` | Module 3 – People Analytics & Workforce Intelligence |
| `ai` | Module 4 – AI-Powered HR Experience & Process Automation |

The `talent` module (Module 2) is divided into six sub-modules:

| Sub-module | Responsibility | Feature | Requirements |
|---|---|---|---|
| `talent.competencies` | Competency catalog, required levels per position, assessed levels per employee | 2.2.4 (shared) | FR-TAL-13 |
| `talent.recruitment` | Requisitions, postings, public careers page, applications, screening, pipeline, interviews, hiring | 2.2.1 | FR-TAL-01…06 |
| `talent.onboarding` | Checklist templates, onboarding and offboarding checklists and tasks | 2.2.2 | FR-TAL-07, 08 |
| `talent.performance` | Review cycles, goals, appraisals, 360° feedback, continuous feedback | 2.2.3 | FR-TAL-09…12 |
| `talent.learning` | Training programs, enrollments, skill gaps, recommendations | 2.2.4 | FR-TAL-14, 15 |
| `talent.career` | Career paths, potential, 9-box grid, critical positions, successors | 2.2.5 | FR-TAL-16…18 |

The `analytics` module (Module 3) has, so far, two sub-modules for feature 3.2.1:

| Sub-module | Responsibility | Feature | Requirements |
|---|---|---|---|
| `analytics.dashboard` | HR dashboard: scope and privacy rules (`service.py`), indicator formulas (`kpis.py`), CSV export; owns no tables (AD-15) | 3.2.1 | FR-ANL-01…06, 08 |
| `analytics.business` | Monthly business figures (revenue) entered by executives and HR, for productivity | 3.2.1 (later also 3.2.2, 3.2.5) | FR-ANL-07 |

### 3.2 Uses Style

An arrow means "uses" (requires the correct presence of). `platform` does not use any business module. The front end uses only the REST API of the back end, never its code.

```mermaid
graph LR
    FE[frontend] -. REST API .-> BE
    subgraph BE[backend]
        CORE[core_hr] --> PLT[platform]
        TAL[talent] --> CORE
        TAL --> PLT
        ANL[analytics] --> CORE
        ANL --> TAL
        ANL --> PLT
        AI[ai] --> CORE
        AI --> TAL
        AI --> ANL
        AI --> PLT
    end
```

This dependency order also defines the implementation order: `platform` → `core_hr` → `talent` → `analytics` → `ai`.

Inside `talent`, the sub-modules use each other as follows. `competencies` is used by most others (AD-12); `career` uses `performance` (ratings for the 9-box grid) and `recruitment` (open internal jobs, AD-11). There are no cycles, so the sub-modules were built in the order competencies → recruitment → onboarding → performance → learning → career. Dashed arrows go to Core HR and use only its services or events (AD-3).

```mermaid
graph LR
    REC[recruitment] --> COMP[competencies]
    LRN[learning] --> COMP
    CAR[career] --> COMP
    CAR --> PERF[performance]
    CAR --> REC
    COMP -. service .-> EMP[core_hr.employees]
    REC -. service .-> EMP
    REC -. service .-> ORG[core_hr.organization]
    ONB[onboarding] -. events + service .-> EMP
    PERF -. service .-> EMP
    LRN -. "service (qualifications)" .-> EMP
    CAR -. service .-> ORG
```

The analytics dashboard uses the other modules only through these service functions (AD-3, AD-15). Functions marked *new* were added for Module 3; they return plain records without names or contact data.

```mermaid
graph LR
    DASH[analytics.dashboard] --> BUS[analytics.business]
    DASH -. "workforce (new), viewer_record" .-> EMP[core_hr.employees]
    DASH -. "list_departments, list_positions, headcount_report" .-> ORG[core_hr.organization]
    DASH -. "monthly_totals (new), arrangements_by_employee" .-> ATT[core_hr.attendance]
    DASH -. "approved_between (new)" .-> LEV[core_hr.leave]
    DASH -. "approved_costs (new)" .-> PAY[core_hr.payroll]
    DASH -. "application_facts, requisition_facts (new)" .-> REC[talent.recruitment]
    DASH -. "latest_ratings, current_goal_progress (new)" .-> PERF[talent.performance]
    DASH -. succession_coverage .-> CAR[talent.career]
```

### 3.3 Layered Style

Every back-end module has the same internal layers. A layer may only use the layer below it.

```mermaid
graph TD
    R["router.py — HTTP API layer"] --> S["service.py — business logic layer"]
    S --> REP["repository.py — data access layer"]
    REP --> M["models.py — database entities"]
```

Request and response validation is done with Pydantic schemas (`schemas.py`) at the router layer.

### 3.4 Aspects Style

Security, privacy and audit concerns cut across all modules. They are implemented once in `platform` and attached to endpoints as dependencies, instead of being repeated inside business logic.

| Aspect | Implementation | Requirement |
|---|---|---|
| Authentication | `get_current_user` dependency | FR-PLT-01, NFR-SEC-03, NFR-SEC-04 |
| Authorization | `require_role(...)` dependency | NFR-SEC-02, NFR-PRV-04 |
| Audit logging | `audit.record(...)` | FR-PLT-05, NFR-PRV-02 |

### 3.5 Generalization Style

Generalization is used only where it fits naturally: all database models inherit from a common SQLAlchemy `Base` class, which provides shared columns such as `id` and timestamps.

### 3.6 Data Model Style

The diagram shows the tables of the platform and of Module 1 with their main columns.
Every table also has `id`, `created_at` and `updated_at` from the common `Base` class.
Columns marked **enc** are encrypted at rest (NFR-PRV-01). Each module owns its tables;
another module reads them only through the owning module's service (AD-3).

Payslips and payroll runs keep a copy of the names, rates and amounts used in the
calculation, so an approved payslip never changes when an employee record, a contract or
`config.yaml` changes later. Leave balances are not stored: they are calculated from the
leave type's entitlement and the employee's requests.

```mermaid
erDiagram
    users ||--o{ user_roles : has
    users ||--o{ notifications : receives
    users |o--o{ audit_logs : "acts in"
    users ||--o| employees : "signs in as"

    departments |o--o{ departments : "parent of"
    departments ||--o{ positions : has
    departments ||--o{ employees : employs
    positions ||--o{ employees : "filled by"
    employees |o--o{ employees : manages

    employees ||--o{ contracts : has
    employees ||--o{ job_history : has
    employees ||--o{ qualifications : has
    employees ||--o{ employee_documents : has
    employees ||--o{ attendance_records : records
    employees ||--o| work_arrangements : "works as"
    employees ||--o{ leave_requests : submits
    leave_types ||--o{ leave_requests : "type of"
    employees ||--o{ salary_components : receives
    payroll_runs ||--o{ payslips : contains
    employees ||--o{ payslips : "paid by"
    employees ||--o{ hr_requests : submits

    users {
        string email UK
        string full_name
        string password_hash "bcrypt"
        bool is_active
    }
    user_roles {
        int user_id FK
        string role
    }
    audit_logs {
        int actor_id FK
        string action
        string entity_type
        int entity_id
        text details
    }
    notifications {
        int user_id FK
        string title
        string link
        bool is_read
    }
    departments {
        string name UK
        string code UK
        int parent_id FK
    }
    positions {
        int department_id FK
        string title
        string grade
        int planned_headcount
    }
    employees {
        int user_id FK, UK
        string employee_no UK
        string first_name
        string last_name
        string email
        string national_id "enc"
        string iban "enc"
        int department_id FK
        int position_id FK
        int manager_id FK
        date hire_date
        string status
        date termination_date
    }
    contracts {
        int employee_id FK
        string contract_type
        date start_date
        date end_date
        string salary "enc"
    }
    job_history {
        int employee_id FK
        int department_id FK
        int position_id FK
        int manager_id FK
        date start_date
        date end_date
        string reason
    }
    qualifications {
        int employee_id FK
        string kind
        string title
        date expires_on
    }
    employee_documents {
        int employee_id FK
        string title
        string category
        string storage_key UK
    }
    attendance_records {
        int employee_id FK
        date work_date
        datetime check_in
        datetime check_out
        int corrected_by_id FK
    }
    work_arrangements {
        int employee_id FK, UK
        string arrangement
    }
    leave_types {
        string code UK
        int annual_days
        bool paid
        bool is_active
    }
    leave_requests {
        int employee_id FK
        int leave_type_id FK
        date start_date
        date end_date
        int days
        string status
    }
    salary_components {
        int employee_id FK
        string kind
        string name
        decimal amount "enc"
        bool recurring
        int year
        int month
    }
    payroll_runs {
        int year
        int month
        string status
        decimal income_tax_rate
        decimal social_security_rate
        decimal total_net
    }
    payslips {
        int run_id FK
        int employee_id FK
        int paid_days
        decimal overtime_hours
        decimal gross "enc"
        decimal income_tax "enc"
        decimal social_security "enc"
        decimal net "enc"
    }
    hr_requests {
        int employee_id FK
        string category
        string subject
        string status
        text response
    }
```

### 3.7 Data Model of Module 2

The tables of the `talent` module, grouped by sub-module. Foreign keys to `positions`, `employees` and `users` point to tables owned by Core HR and the platform; the talent module reads them only through their services (AD-3).

```mermaid
erDiagram
    competencies ||--o{ position_competencies : "required by"
    competencies ||--o{ employee_competencies : "assessed in"
    positions ||--o{ position_competencies : requires
    employees ||--o{ employee_competencies : has

    positions ||--o{ job_requisitions : "opened for"
    job_requisitions ||--o| job_postings : "published as"
    job_postings ||--o{ applications : receives
    users |o--o{ applications : "candidate"
    employees |o--o{ applications : "internal applicant"
    applications ||--o{ stage_changes : records
    applications ||--o{ interviews : has
    interviews ||--o{ scorecards : "rated in"

    checklist_templates ||--o{ template_tasks : contains
    employees ||--o{ checklists : has
    checklists ||--o{ checklist_tasks : contains

    review_cycles ||--o{ goals : contains
    review_cycles ||--o{ reviews : contains
    employees ||--o{ goals : owns
    goals ||--o{ key_results : "measured by"
    employees ||--o{ reviews : "reviewed in"
    reviews ||--o{ feedback_requests : "360 for"
    employees ||--o{ feedback_notes : receives

    training_programs ||--o{ training_competencies : develops
    competencies ||--o{ training_competencies : "developed by"
    training_programs ||--o{ enrollments : has
    employees ||--o{ enrollments : attends

    career_paths ||--o{ career_path_steps : "made of"
    positions ||--o{ career_path_steps : "step in"
    employees ||--o{ potential_ratings : "rated in"
    positions ||--o| critical_positions : "marked as"
    critical_positions ||--o{ successors : has
    employees ||--o{ successors : "nominated as"

    competencies {
        string name UK
        string category
    }
    position_competencies {
        int position_id FK
        int competency_id FK
        int required_level "1-5"
    }
    employee_competencies {
        int employee_id FK
        int competency_id FK
        int level "1-5"
        int assessed_by_id FK
    }
    job_requisitions {
        int position_id FK
        int requested_by_id FK
        int seats
        string status
    }
    job_postings {
        int requisition_id FK
        string title
        string visibility "internal, external, both"
        string status
        date closes_on
    }
    applications {
        int posting_id FK
        int candidate_user_id FK
        int employee_id FK
        string full_name
        string email
        string cv_storage_key
        text skills
        decimal match_score
        string stage
        datetime anonymized_at
    }
    stage_changes {
        int application_id FK
        string from_stage
        string to_stage
        int changed_by_id FK
    }
    interviews {
        int application_id FK
        datetime scheduled_at
        string status
    }
    scorecards {
        int interview_id FK
        int interviewer_id FK
        text ratings
        string recommendation
    }
    checklist_templates {
        string kind "onboarding, offboarding"
        string name
    }
    template_tasks {
        int template_id FK
        string title
        string responsible "hr, it, manager, employee"
        int due_offset_days
    }
    checklists {
        int employee_id FK
        string kind
        date start_date
        string status
    }
    checklist_tasks {
        int checklist_id FK
        string title
        string responsible
        int assignee_user_id FK
        date due_date
        datetime completed_at
    }
    review_cycles {
        string name
        date start_date
        date end_date
        string status
    }
    goals {
        int cycle_id FK
        int employee_id FK
        string kind "okr, kpi"
        int weight
        decimal target_value
        decimal current_value
    }
    key_results {
        int goal_id FK
        string title
        decimal target
        decimal current
    }
    reviews {
        int cycle_id FK
        int employee_id FK
        int self_rating
        int manager_rating
        string status
    }
    feedback_requests {
        int review_id FK
        int reviewer_id FK
        string relationship
        int rating
        text comment
    }
    feedback_notes {
        int to_employee_id FK
        int from_employee_id FK
        string kind "recognition, development"
        text text
    }
    training_programs {
        string title
        int capacity
        date start_date
        string certificate_name
    }
    training_competencies {
        int program_id FK
        int competency_id FK
        int level_gained
    }
    enrollments {
        int program_id FK
        int employee_id FK
        string status
    }
    career_paths {
        string name
    }
    career_path_steps {
        int path_id FK
        int position_id FK
        int step_no
    }
    potential_ratings {
        int employee_id FK
        string potential "low, medium, high"
        int rated_by_id FK
    }
    critical_positions {
        int position_id FK, UK
        string reason
    }
    successors {
        int critical_position_id FK
        int employee_id FK
        string readiness "now, 1-2 years, 3+ years"
    }
```

### 3.8 Data Model of Module 3

Analytics owns one table so far; all other figures are read live from Core HR and talent (AD-15).

```mermaid
erDiagram
    business_figures {
        int year
        int month
        decimal revenue
        string note
        string updated_by_name
    }
```

`(year, month)` is unique: one figure per month, which can be corrected later. Revenue is company-wide, so revenue-based indicators exist only for the whole company.

---

## 4. Component & Connector Views

### 4.1 Multi-tier Client-Server Style

```mermaid
graph LR
    subgraph Presentation Tier
        B[Web Front End<br/>in the browser]
        C[Public Careers Page<br/>candidates, no sign-in]
        X[External System]
    end
    subgraph Application Tier
        F[FastAPI REST API]
    end
    subgraph Data Tier
        D[(SQLite Database)]
    end
    B -- HTTP / REST JSON --> F
    X -- HTTP / REST JSON --> F
    C -- HTTP / REST JSON<br/>public endpoints only --> F
    F -- SQL via SQLAlchemy --> D
```

The front end and external systems are equal clients of the same REST API, which is documented with OpenAPI. The public careers page is the only client used by people outside the company: without signing in it can only list published external postings; applying requires a candidate account (NFR-SEC-05). The front end's static files (HTML, CSS, JavaScript) are downloaded once and then exchange only JSON data with the API.

### 4.2 Publish-Subscribe Style

```mermaid
graph LR
    CORE[core_hr] -- publish --> BUS((Event Bus))
    TAL[talent] -- publish --> BUS
    BUS -- notify --> NOT[platform.notifications]
    BUS -- notify --> WF[ai.workflows]
    BUS -- notify --> TALS[talent.onboarding]
    BUS -- notify --> ANLS[analytics]
```

| Event | Publisher | Subscribers |
|---|---|---|
| `employee.hired` | core_hr | notifications (the manager), talent.onboarding (onboarding checklist), workflows *(Module 4)* |
| `employee.manager_changed` | core_hr | notifications (the new manager) |
| `employee.terminated` | core_hr | users (blocks sign-in), notifications (the manager), talent.onboarding (offboarding checklist) |
| `leave.requested` | core_hr | notifications (the manager) |
| `leave.approved` | core_hr | notifications (the employee) |
| `leave.rejected` | core_hr | notifications (the employee) |
| `payroll.approved` | core_hr | notifications (every employee in the run) |
| `hr_request.submitted` | core_hr | notifications (every HR user) |
| `hr_request.resolved` | core_hr | notifications (the employee) |
| `requisition.submitted` | talent | notifications (every HR user) |
| `requisition.decided` | talent | notifications (the requesting manager) |
| `application.submitted` | talent | notifications (every recruiter) |
| `application.stage_changed` | talent | notifications (the applicant) |
| `interview.scheduled` | talent | notifications (the interviewers and the applicant) |
| `candidate.hired` | talent | notifications (the applicant), analytics *(Module 3)* |
| `checklist.created` | talent | notifications (every HR user) |
| `checklist.task_assigned` | talent | notifications (the assignee) |
| `feedback.requested` | talent | notifications (the reviewer) |
| `review.completed` | talent | notifications (the employee), analytics *(Module 3)* |
| `feedback.given` | talent | notifications (the employee who received continuous feedback) |
| `enrollment.requested` | talent | notifications (the employee's manager) |
| `enrollment.decided` | talent | notifications (the employee) |

### 4.3 Shared-Data Style

All modules store their data in a single database, which acts as the single source of truth for employee information. Each module owns its tables: it may write only to its own tables and reads other modules' data through their services.

### 4.4 Pipe-and-Filter Style

*Planned for Module 3: the attrition prediction pipeline (extract → anonymize → build features → train / predict).*

The HR dashboard (3.2.1) already follows the same idea inside one request: *gather* (bulk service calls) → *scope* (company, department or reporting tree) → *aggregate* (per month and department) → *protect* (hide small groups) → *compare* (targets and alerts).

### 4.5 Hiring Flow (Module 2)

This sequence shows how the components cooperate when a recruiter hires an applicant (FR-TAL-06, AD-9, AD-10). All steps run in one database transaction (NFR-REL-03).

```mermaid
sequenceDiagram
    actor R as Recruiter
    participant API as talent.recruitment router
    participant REC as recruitment service
    participant EMP as core_hr.employees service
    participant BUS as Event Bus
    participant ONB as talent.onboarding
    participant NOT as platform.notifications
    participant DB as Database

    R->>API: POST /api/applications/{id}/hire
    API->>REC: hire(application, position, manager, start date)
    REC->>DB: application stage = hired, requisition seats filled
    REC->>EMP: create_employee(...)
    EMP->>DB: employee, account, job history
    EMP->>BUS: publish employee.hired
    BUS->>ONB: create onboarding checklist and tasks
    BUS->>NOT: notify the manager and the task owners
    EMP->>DB: commit (everything above together)
    REC->>BUS: publish candidate.hired
    API-->>R: 201 Created (employee id)
```

### 4.6 HR Dashboard Request (Module 3)

How the dashboard is calculated for one request (FR-ANL-01…08, AD-15…17). It only reads, so nothing is locked or written, except the audit entry of a CSV export.

```mermaid
sequenceDiagram
    actor U as HR / executive / manager
    participant API as analytics router
    participant DSH as dashboard service
    participant CORE as core_hr services
    participant TAL as talent services
    participant BUSF as analytics.business
    participant K as kpis (pure functions)

    U->>API: GET /api/analytics/dashboard?department_id&months
    API->>DSH: dashboard(user, department, months)
    DSH->>CORE: workforce, departments, positions, headcount report
    DSH->>DSH: scope from roles (company, department or reporting tree)
    DSH->>CORE: attendance totals per month (summed in SQL), approved leave, approved payroll costs
    DSH->>TAL: application and requisition facts, ratings, goal progress, succession
    DSH->>BUSF: revenue by month (HR and executives, whole company)
    DSH->>K: headcount, turnover, absence, rates, status vs targets
    DSH->>DSH: hide figures of groups under min_group_size (NFR-PRV-08)
    API-->>U: 200 dashboard JSON (aggregates only)
```

---

## 5. Allocation Views

### 5.1 Deployment Style

```mermaid
graph LR
    subgraph User Device
        B[Web Browser<br/>running the front end]
    end
    subgraph Application Server
        subgraph Docker Container
            U[Uvicorn + FastAPI<br/>REST API and static front-end files]
        end
        V[(Volume: SQLite file and uploaded documents)]
    end
    B -- HTTPS --> U
    U --> V
```

For simple installation, the FastAPI application also serves the front end's static files. Because the front end only talks to the API, it can instead be served by any static web server or CDN. In a production setting, the API can run as several instances behind a load balancer with PostgreSQL as the database, which improves Performance and Reliability without code changes.

### 5.2 Install Style

```
hrm/
├── backend/
│   ├── app/              # back-end source code, one package per module
│   ├── tests/            # automated tests, named after requirement IDs
│   ├── config.yaml       # business rules and settings
│   ├── seed*.py          # generate demo data (Core HR, talent, analytics)
│   ├── pyproject.toml    # Python dependencies, managed with uv
│   ├── uv.lock           # exact, locked dependency versions
│   └── requirements.txt  # the same locked versions, for installing with pip
├── frontend/             # static HTML, CSS and JavaScript pages
├── docs/                 # architecture and requirements documents
├── Dockerfile
├── CHANGELOG.md          # notable changes to the project
└── README.md             # project structure and run instructions
```

Dependencies are managed with **uv**. The lock file guarantees that every developer, the test environment and the deployed system use exactly the same library versions. `requirements.txt` is generated from the lock file, so the system can also be installed with plain `pip`.

### 5.3 Work Assignment Style

*Team member names will be added.* Each module owner implements both the back-end module and its front-end pages.

| Module | Owner |
|---|---|
| `platform` and shared front-end layout | Shared by all members |
| `core_hr` | Member 1 |
| `talent` | Member 2 |
| `analytics` | Member 3 |
| `ai` | Member 4 |

---

## 6. Mapping of Styles to Quality Attributes

| Style / Decision | Quality Attributes |
|---|---|
| Decomposition, Uses, Layered (AD-1, AD-2, AD-3) | Modifiability, Testability |
| Aspects (AD-6) | Security, Data Privacy |
| Data Model with encrypted fields | Data Privacy |
| Multi-tier Client-Server, API-first (AD-5, AD-8) | Interoperability, Testability, Performance |
| Publish-Subscribe (AD-4) | Modifiability, Reliability |
| Shared-Data with transactions | Reliability |
| Deployment | Performance, Reliability |
| Configuration of business rules (AD-7) | Modifiability |
| Hiring through the Core HR service in one transaction (AD-9) | Reliability, Modifiability |
| Onboarding as event subscriber (AD-10) | Modifiability |
| One pipeline for external and internal candidates (AD-11) | Modifiability, Testability, Usability |
| Shared competency catalog (AD-12) | Modifiability |
| Replaceable screening strategy (AD-13) | Modifiability, Testability |
| Pipeline state machine and service-layer privacy rules (AD-14) | Reliability, Security, Data Privacy |
| Analytics reads live data through services, aggregates in SQL (AD-15) | Performance, Reliability, Data Privacy |
| Indicator formulas as pure functions (AD-16) | Testability, Modifiability |
| Privacy by aggregation and role-based scope (AD-17) | Data Privacy, Security |

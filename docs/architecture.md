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
```

| Module | Responsibility |
|---|---|
| `frontend` | Web pages for all roles; calls the REST API, contains no business logic |
| `platform` | Authentication, users and roles, audit log, notifications, event bus |
| `core_hr` | Module 1 – Core HR & Workforce Administration |
| `talent` | Module 2 – Talent Acquisition & Development |
| `analytics` | Module 3 – People Analytics & Workforce Intelligence |
| `ai` | Module 4 – AI-Powered HR Experience & Process Automation |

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

---

## 4. Component & Connector Views

### 4.1 Multi-tier Client-Server Style

```mermaid
graph LR
    subgraph Presentation Tier
        B[Web Front End<br/>in the browser]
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
    F -- SQL via SQLAlchemy --> D
```

The front end and external systems are equal clients of the same REST API, which is documented with OpenAPI. The front end's static files (HTML, CSS, JavaScript) are downloaded once and then exchange only JSON data with the API.

### 4.2 Publish-Subscribe Style

```mermaid
graph LR
    CORE[core_hr] -- publish --> BUS((Event Bus))
    TAL[talent] -- publish --> BUS
    BUS -- notify --> NOT[platform.notifications]
    BUS -- notify --> WF[ai.workflows]
    BUS -- notify --> TALS[talent.onboarding]
```

| Event | Publisher | Subscribers |
|---|---|---|
| `employee.hired` | core_hr | notifications (the manager), onboarding *(Module 2)*, workflows *(Module 4)* |
| `employee.manager_changed` | core_hr | notifications (the new manager) |
| `employee.terminated` | core_hr | users (blocks sign-in), notifications (the manager), offboarding *(Module 2)* |
| `leave.requested` | core_hr | notifications (the manager) |
| `leave.approved` | core_hr | notifications (the employee) |
| `leave.rejected` | core_hr | notifications (the employee) |
| `payroll.approved` | core_hr | notifications (every employee in the run) |
| `hr_request.submitted` | core_hr | notifications (every HR user) |
| `hr_request.resolved` | core_hr | notifications (the employee) |

### 4.3 Shared-Data Style

All modules store their data in a single database, which acts as the single source of truth for employee information. Each module owns its tables: it may write only to its own tables and reads other modules' data through their services.

### 4.4 Pipe-and-Filter Style

*Planned for Module 3: the attrition prediction pipeline (extract → anonymize → build features → train / predict).*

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
│   ├── seed.py           # generates demo data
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

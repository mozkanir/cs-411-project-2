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

### AD-18: Explainable statistical forecasting instead of machine learning (3.2.2)
- **Decision:** Workforce forecasts use transparent models in `analytics/planning/forecast.py`, pure functions like the dashboard formulas (AD-16): a stock-flow model for the supply (monthly attrition measured in the history, signed hires, known leavers) with a Poisson range, a demand derived from the business objectives (revenue growth ÷ productivity change) or the plan's department targets, a hiring plan that fills the gap, availability by calendar month for capacity, and costs from approved payroll with seasonal bonuses and planned raises. Small departments' attrition is pulled toward the company rate (credibility weighting). The exit forecast is checked against the past (a backtest of the previous year).
- **Rationale:** Executives and HR must understand and defend a staffing or budget decision; every number can be traced to one rule and one measured input (Testability, Usability). A company of a few hundred people has too little history to train a reliable model, and the method works from the first year of data.
- **Trade-off:** The models do not learn interactions (e.g. attrition rising with overtime). Machine learning comes with 3.2.3 (attrition prediction); its predicted exits can later replace the attrition rate without changing the API.

### AD-19: Plans are stored, forecasts are not (3.2.2)
- **Decision:** `analytics.planning` owns the workforce plans (the business objectives with a draft → approved → archived life cycle; one approved plan at a time, approved only by an executive and then locked). The forecast is calculated from live data on every request, like the dashboard (AD-15), for the approved plan, any draft or the historical trend.
- **Rationale:** Objectives are decisions that need an owner, an approval and an audit trail (Security, Accountability); forecasts are results that must always reflect the latest hire, exit or payroll run (Reliability). Drafts can be compared with the approved plan before an executive approves them.
- **Trade-off:** Old forecasts cannot be re-read as they were; the CSV export (audited) keeps a copy when one is needed.

### AD-20: Attrition prediction as a pipe-and-filter batch job with an explainable model (3.2.3)
- **Decision:** `analytics.attrition` trains its model in a batch job, `pipeline.run`, made of filters: *extract* (bulk service calls, read-only) → *anonymize* (pseudonyms, protected attributes dropped) → *facts* (monthly numbers) → *person-months* (training table) → *train* → *validate* → *score*. The model is a logistic regression on person-months (a discrete-time survival model) with standardized, winsorized features and an L2 penalty, written as pure functions in `model.py` and `features.py` (like AD-16, AD-18). It is validated by cross-validation grouped by person, against a department-rate baseline, and by a backtest on the last months. Unlike the dashboard and the forecast, the result is **stored**: the run with its coefficients and quality figures, and the risk of every current employee with the contribution of each factor. The service saves a run in one transaction; the newest run is active.
- **Rationale:** Learning from all employees and a year of history takes too long to repeat on every page load, and a risk must stay the same while HR and managers discuss it; stored runs also allow comparing a person's risk with the previous run and checking later who actually left (Performance, Reliability). The person-month design uses every month of every employee, including people who joined or left during the year, so a company of a few hundred people has enough examples. A linear model can be explained factor by factor to HR, managers and the Data Protection Officer, and every prediction splits into additive contributions (Usability, Testability). The pipeline's filters can be replaced one by one, e.g. a gradient-boosting model in *train*, without changing the API (Modifiability).
- **Trade-off:** Scores are as old as the last run (a stale model is flagged after `retrain_days`); interactions between factors are only learned if they are added as features. The model run is pure Python: about 5 s for 5,000 employees (NFR-PERF-06), which is fine for a job but not for a request.

### AD-21: Individual risk scores are sensitive personal data with human oversight (3.2.3)
- **Decision:** The attrition service extends the analytics privacy rules (AD-17): aggregates as on the dashboard, but individual risks only for HR and the direct manager (without pay values), never for the person themself, colleagues or executives. Age, gender, names and department never enter the model; the *anonymize* filter removes them before features are built. Views and exports are audited; only the active and the previous run keep personal scores (data minimization). The system suggests retention actions from the main factors, but every action is planned, completed and recorded by a person; nothing is decided automatically, and employees are never told their score.
- **Rationale:** A predicted resignation could harm a person if it were visible to the wrong people or used for decisions about them (KVKK / GDPR, stakeholder 9). Leaving out protected attributes and the department keeps the model from explaining risk with who someone is instead of what can be changed (Data Privacy, Security).
- **Trade-off:** The model cannot use some predictive information, and executives see risk only in aggregate.

### AD-22: Skills intelligence calculated live from the shared catalog with an explainable readiness score (3.2.4)
- **Decision:** `analytics.skills` reads the competency catalog, the required levels of every position and the assessed levels of every person through new bulk functions of `talent.competencies` (`all_required_levels`, `all_employee_levels`, `assessed_on`), open trainings and their participants through `talent.learning.program_facts`, and computes everything on each request with pure functions in `analytics/skills/matching.py`, like the dashboard (AD-15, AD-16). A person's fit to a role is the *readiness* of the talent module (the share of the required levels held, AD-12), so the career page, the skills page and the matching agree. Gaps, coverage, experts, bench strength, the gap levels a training closes and the progress of targets are each one rule. Matching does not propose moves to a lower grade.
- **Rationale:** Levels change whenever a manager assesses someone or a training is completed; reading them live keeps one source of truth with no copy of personal data (Reliability, Data Privacy). A transparent score lets HR explain to an employee and a manager why a role fits and what is missing, which an embedding or a learned ranking could not (Usability, Testability). A company of a few hundred people has no history of "successful moves" to learn from.
- **Trade-off:** The score weighs every required competency equally and ignores experience in the role; levels have no history, so skill gaps have no trend yet. Module 4 can register a learned matcher later behind the same functions, like the screener (AD-13).

### AD-23: Skill targets and role suggestions are stored decisions; matches are suggestions under human oversight (3.2.4)
- **Decision:** `analytics.skills` owns two tables: *skill targets* (future demand for a competency, set by HR or an executive, audited) and *role suggestions* (HR or the direct manager pointed an employee to a role). Everything else is calculated. The privacy rules of AD-17 and AD-21 apply: aggregates for HR, executives and managers with small groups hidden; names only for HR and direct managers; an attrition risk level next to a name only for HR; views of names and exports audited. A suggestion notifies the employee through the event bus (`role.suggested`); the employee decides whether to apply through the internal job posting (AD-11).
- **Rationale:** A target is a decision with an owner and a due date, like a workforce plan (AD-19); recording suggestions prevents repeated nudges and leaves an audit trail (Accountability, Security). Keeping the decision with people avoids automated decisions about careers (KVKK / GDPR, stakeholder 9) while still turning the analysis into action (Usability).
- **Trade-off:** Suggestions have no status (accepted or declined); the outcome is visible only through the recruitment pipeline.

### AD-24: Scenario simulation reuses the forecast's measurement and models as pure functions (3.2.5)
- **Decision:** `analytics.scenarios` does not have its own forecasting logic. `planning.measure` (extracted from the forecast) measures the history once per request for every department; the scenario service turns every department into a *unit* and every change into a *lever*, and `analytics/scenarios/simulation.py` projects the baseline and the scenario with the same stock-flow model as the forecast, as pure functions like AD-16 and AD-18. A department has *work* (the headcount the objectives require, less what a reduction removes, plus what moves in) and *capacity* (the work plus extra hires): missing capacity is work left undone (revenue at risk) and overtime, extra capacity relieves overtime. Behavioural effects come from the active attrition model (3.2.3): its view (`attrition.model_view`) rates the scored people again with changed overtime, pay against peers and time since the last raise, and the department's exit rate changes by the voluntary share of exits × the change of their risk. Trainings and hires into a role change skill coverage through `skills.what_if` (3.2.4). Each change is also simulated on its own, and the sensitivity check repeats the projection with other assumptions. Nothing is stored (AD-15, AD-19).
- **Rationale:** With no changes a scenario equals the forecast with the plan (tested), so every difference is the effect of a decision, not of a second model (Reliability, Testability). Each business rule is one line HR and executives can check by hand; the ranges of the sensitivity check show how much the verdict depends on assumptions the history cannot measure (Usability). The modules stay decoupled: scenarios use only service functions of planning, attrition and skills (AD-3), and a better attrition or skills model improves scenarios without changing them (Modifiability). A request takes well under a second for a few hundred people and about one second for 5,000 (NFR-PERF-08).
- **Trade-off:** Effects are the model's associations, not proven causes (a raise resets "years since the last raise", its size is not learned); revenue does not grow with extra people beyond the objectives; layoffs affect average people, not named ones.

### AD-25: Scenarios are stored proposals with an executive decision under human oversight (3.2.5)
- **Decision:** `analytics.scenarios` owns two tables: *scenarios* (name, purpose, the plan they start from, overrides, status draft → submitted → accepted or rejected, the decision and its reason) and their *changes*. Submitting locks a scenario; only an executive decides (`require_role(Role.EXECUTIVE)`), with a reason for a rejection. The events `scenario.submitted` and `scenario.decided` notify the executives, HR and the author. An accepted scenario becomes a draft workforce plan through `planning.create_plan` (department targets = the headcounts the scenario reaches), so the forecast follows the decision once an executive approves that plan (AD-19). Results show only aggregates; pay adjustments and model effects are computed per person inside the service and leave it only as sums of groups, with small groups hidden (AD-17, AD-21).
- **Rationale:** A restructuring or a compensation change is a decision with an owner, a reason and an audit trail, like a workforce plan (Accountability, Security). Keeping individual pay gaps and risks inside the service lets HR simulate pay equity and retention without exposing anyone (Data Privacy, NFR-PRV-11). The system recommends and warns; people decide, and no record changes until a plan is approved and carried out (KVKK / GDPR, stakeholder 9).
- **Trade-off:** An accepted scenario changes nothing by itself: HR must turn it into a plan and an executive must approve that plan, one extra step.

### AD-26: One gateway to interchangeable language models (Module 4)
- **Decision:** All features call a language model only through `ai.llm.gateway`. The gateway uses a small client interface (Strategy): one HTTP client for the standard chat-completions protocol, written with `httpx` and without a provider's SDK, and one client with offline rules. A call goes redact → model of the task (with retries) → fallback model → offline rules → restore → audit, within a time budget. A model that keeps failing is rested for a while. Answers are checked against the offered tools or the expected schema.
- **Rationale:** Providers and models change quickly; with one entry point, a change of the provider is a change in `config.yaml` (NFR-MOD-08, Modifiability), and no feature can skip redaction or audit (Data Privacy). The offline rules are both the degraded mode and the mode without a key, so the Copilot, document intake, memos and survey analysis always give a result (NFR-REL-05, Reliability).
- **Trade-off:** Only what all providers have in common is used. The offline rules understand common English requests, not free language. Answers are not streamed. Resting models are remembered per process.

### AD-27: Open-weight models, on Groq by default and on-premise by configuration
- **Decision:** The default model is `qwen/qwen3.8-27b` on Groq, with `openai/gpt-oss-120b` as the automatic fallback. Both have open weights. With `ai.llm.provider: local`, the same client calls a server of the customer (e.g. Ollama or vLLM) with a model of the same family.
- **Rationale:** Groq answers fast enough for a chat and needs no GPU of our own (Performance). Open weights avoid a lock-in: a customer who does not want any text to leave the company runs the model themself, without a code change (Data Privacy, Modifiability).
- **Trade-off:** The default model is a *Preview* model at Groq and may be removed at short notice; this is why the fallback is a *Production* model. With Groq, redacted text leaves the company and the rate limits of the plan apply. Smaller on-premise models are less accurate, so a model should be checked with the evaluation script before it is used.

### AD-28: The model sees as little as possible
- **Decision:** The Copilot's model gets the question, policy passages, the list of tools, an open proposal and the last questions. It chooses a tool; the result is rendered for the user with templates and never sent back, and the gateway refuses messages with tool results. The gateway replaces identifiers (national ID, IBAN, card, phone, e-mail) by labels in every message and restores them in the answer. Decision support sends factors about "Person A" instead of names, and managers' direct reports get such labels in the chat. A call is audited with user, task, provider, model, outcome, duration and token counts, never with its content.
- **Rationale:** Data that is not sent cannot leak, be stored by a provider or be changed by the model: balances and salaries are always the figures of the system (Data Privacy, Security, NFR-PRV-12, NFR-PRV-13). One place for redaction protects all features.
- **Trade-off:** The model cannot summarise or combine personal figures. Other names that a user types in the chat are not recognised and are sent; on-premise operation avoids this.

### AD-29: Policy search with BM25 behind a strategy, answers only with sources
- **Decision:** Policies are split into passages when they are saved. A `Retriever` finds the best passages for a question; the shipped one is BM25 in plain Python, chosen in `config.yaml`. The model may answer only from these passages and must cite them. Code checks the citations: a text without a valid source is replaced by "I don't know – please contact HR".
- **Rationale:** An HR assistant must not invent rules; sources let the user check an answer (Usability, Reliability). BM25 needs no embedding model, GPU or vector database, is fast, gives the same result every time and keeps the index inside the system (Performance, Testability, Data Privacy).
- **Trade-off:** BM25 compares words, so a question with other words than the policy may find nothing. A citation proves that the passage exists, not that the sentence repeats it correctly. An embedding retriever can be added behind the same interface.

### AD-30: Tools by role, identity from the session, and confirmation before every change
- **Decision:** The model is offered only the tools of the user's roles, and the code checks the role again. Tools that read data have no parameter for a person; they always use the signed-in user. Tools that change something only create a *pending action* on the server with validated arguments. The user sees a card built from database records, not from text of the model, and only the Confirm button runs the stored arguments, once, within 10 minutes, after all checks are repeated. A correction in the chat ("make it 2 days") replaces the card; a user has one open action. Risk tiers decide what Confirm needs: nothing more for own requests (low), a reason for a decision on team leave (medium), a reason and the typed name of the person for ending an employment (high). There is no tool that deletes personal data.
- **Rationale:** A model can be talked into anything (prompt injection), so it must not be part of the access control (Security, NFR-SEC-06). Existing services carry out the action with the real user, so their rules, audit entries and events apply as on their own pages (AD-3). The card shows exactly what will happen before it happens (Usability).
- **Trade-off:** Every change costs one more click, and "yes" in the chat does not confirm. Each new action needs code for its card and its checks.

### AD-31: Workflows as YAML definitions run by a persistent state machine
- **Decision:** A workflow is a YAML file with a form and five kinds of steps (approval, notify, action, condition, timer), validated when it is loaded. It contains no code; action steps name an entry of a whitelist, which calls the service of the owning module with the requester or the approver as the user. `ai.workflows.engine` is a state machine whose complete state is in the database: each step is one transaction, a version column prevents parallel moves, and an instance keeps the definition it started with. A ticker in the application process continues what is due: timers, escalations, and the steps of workflows started by an event. Event handlers run inside the publisher's transaction (AD-4, AD-9), so they only create the instance.
- **Rationale:** HR processes differ per company and change often (NFR-MOD-09, Modifiability). Keeping the state in the database makes workflows survive a restart and steps run exactly once (NFR-REL-06, Reliability). Because a handler only adds a row, a workflow can neither slow down nor break a hire or a leave approval. Jumps only go forward, so every workflow ends.
- **Trade-off:** No parallel branches, loops or graphical editor; a new file needs a restart. Deadlines are met to the nearest tick (`tick_seconds`). The existing approval flows of the other modules stay as they are, so there are two ways an approval can be implemented.

### AD-32: Decision support orchestrates existing results and never scores people itself
- **Decision:** `ai.decisions` collects match scores, readiness, gaps, ratings and trainings through the services of `talent` and `analytics` with the signed-in user, keeps their order, and lets the model only explain the factors. The explanation is checked: a number or person that was not in the input leads to a template text. A person accepts, chooses differently or rejects with a reason; the decision is recorded and changes nothing else. Attrition risk follows AD-21: it is shown live to HR and the direct manager, never in recruitment, and is neither stored in a memo nor sent to a model.
- **Rationale:** A second score would contradict the pages HR already uses and could not be explained (Reliability, Testability). Transparent factors, a human decision with a reason and an oversight report support the rules for automated decisions (KVKK / GDPR, stakeholder 9) and show whether people only follow the system.
- **Trade-off:** A memo is only as good as the underlying data, and the recommended action still has to be carried out on its own page. Memos are calculated live, which takes a few seconds for team allocation in a very large company.

### AD-33: Survey anonymity by data model, with a threshold and protection against subtraction
- **Decision:** A response has no user and no time, only a group of departments. Who took part is a separate record without a link to the response; it prevents a second answer and is deleted when the survey ends. Departments with fewer than *k* people are joined with their parent department when a survey is published. Results appear only after the end and only for groups with at least *k* responses (default 5); if a hidden group could be calculated from the total and the visible groups, one more group is hidden. Free texts are classified without their group and then deleted.
- **Rationale:** People answer honestly only if nobody can find out who said what. A missing link in the tables also holds for administrators and for a stolen database, while a permission check does not (Data Privacy, NFR-PRV-14).
- **Trade-off:** Answers cannot be changed or withdrawn, nobody can be reminded personally, and small departments often see no result of their own. If everyone in a visible group gives the same answer, the average reveals it.

### AD-34: A deterministic stand-in for the language model in tests
- **Decision:** Automated tests use the offline rules or a scripted client behind the interface of AD-26, which also plays a manipulated model and records everything that would have been sent. No test and no demo data calls a real provider. The quality of real models is measured separately with `scripts/eval_copilot.py`, which asks fixed questions in a fictional company.
- **Rationale:** Tests stay fast, free and repeatable, and run without a key (NFR-TST-02, Testability). Attacks and failures that a real model shows rarely can be tested every time (Security, Reliability).
- **Trade-off:** The tests prove that the code around the model is safe, not that a model answers well; the evaluation has to be repeated when the model or a prompt changes.

### AD-35: Document intake reads only what the process needs, and people check it twice
- **Decision:** An uploaded medical report is reduced inside the system before a model sees it: only lines with dates or numbers of days, in which every word outside a fixed list is masked, and the line with the institution, unless it names a medical speciality. Patient data and the diagnosis are never sent, extracted or copied to the leave request. The employee checks the fields, then a workflow starts and HR compares them with the document. Only the owner and HR can open the file, which is deleted after a retention period.
- **Rationale:** A medical report is health data, the most sensitive data in the system, but the process needs two dates (data minimization; Data Privacy, NFR-PRV-12). Two checks by people make errors of the model harmless (Reliability).
- **Trade-off:** There is no text recognition for photos and scans; the employee types the dates. An unusual institution name could contain a speciality that is not recognised, so the local provider is recommended for this task.

### AD-36: Secrets only from the environment or `backend/.env`
- **Decision:** The provider key `GROQ_API_KEY` and the `HRM_…` secrets are read from environment variables or from `backend/.env`, with a small built-in parser; environment variables win. The file is ignored by git; `.env.example` is the template. A provider key in `config.yaml` stops the start with an error, and tests never read the developer's file.
- **Rationale:** `config.yaml` is in version control and is shared (AD-7); a secret there would be published sooner or later (Security, NFR-SEC-08). A file makes the local setup easy, while a server can use its own secret management.
- **Trade-off:** The file itself is not encrypted, so it must be protected by the file permissions of the server.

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
    ANL --> A1[dashboard] & A2[business] & A3[planning] & A4[attrition] & A5[skills] & A6[scenarios]
    AI --> I1[llm] & I2[copilot] & I3[workflows] & I4[decisions] & I5[engagement]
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

The `analytics` module (Module 3) has six sub-modules for features 3.2.1 to 3.2.5:

| Sub-module | Responsibility | Feature | Requirements |
|---|---|---|---|
| `analytics.dashboard` | HR dashboard: scope and privacy rules (`service.py`), indicator formulas (`kpis.py`), CSV export; owns no tables (AD-15) | 3.2.1 | FR-ANL-01…06, 08 |
| `analytics.business` | Monthly business figures (revenue) entered by executives and HR, for productivity and the revenue forecast | 3.2.1, 3.2.2, 3.2.5 | FR-ANL-07 |
| `analytics.planning` | Workforce plans (business objectives, approval) and the workforce forecast: models (`forecast.py`), measurement and recommendations (`service.py`), CSV export (AD-18, AD-19) | 3.2.2 | FR-ANL-09…14 |
| `analytics.attrition` | Attrition prediction: the pipeline (`pipeline.py`), features (`features.py`) and model (`model.py`) as pure functions; model runs, risk scores and retention actions; scope and privacy rules (`service.py`) (AD-20, AD-21) | 3.2.3 | FR-ANL-15…20 |
| `analytics.skills` | Skills and talent intelligence: coverage, gaps, bench strength, matching and development as pure functions (`matching.py`); skill targets and role suggestions; scope and privacy rules (`service.py`) (AD-22, AD-23) | 3.2.4 | FR-ANL-21…26 |
| `analytics.scenarios` | Scenario analysis and decision support: scenarios and their changes with the executive's decision; the simulation as pure functions (`simulation.py`); business impact, behavioural effects, each change alone, sensitivity, alerts and comparison (`service.py`) (AD-24, AD-25) | 3.2.5 | FR-ANL-27…32 |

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

Inside `ai`, `copilot`, `workflows`, `decisions` and `engagement` use `llm` and not each other; no other module uses `ai`.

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

Workforce planning (3.2.2) reuses the same bulk functions and the dashboard's pure helpers (`kpis.Timeline`, `kpis.absence`, `kpis.subtree`); it adds no new function to other modules.

```mermaid
graph LR
    PLAN[analytics.planning] --> BUS[analytics.business]
    PLAN --> KPI["analytics.dashboard (kpis only)"]
    PLAN -. "workforce (incl. signed hires and known leavers)" .-> EMP[core_hr.employees]
    PLAN -. "list_departments, list_positions, headcount_report" .-> ORG[core_hr.organization]
    PLAN -. monthly_totals .-> ATT[core_hr.attendance]
    PLAN -. approved_between .-> LEV[core_hr.leave]
    PLAN -. approved_costs .-> PAY[core_hr.payroll]
    PLAN -. "application_facts, requisition_facts" .-> REC[talent.recruitment]
    PLAN -. "publishes workforce_plan.approved" .-> EVT[platform.events]
```

Attrition prediction (3.2.3) adds three bulk functions to other modules, all without names or salaries: `employees.career_moves` (days of raises and job changes), `employees.directory` (name and job of people the viewer may see) and `performance.rating_history` (every final rating with the day it became known).

```mermaid
graph LR
    ATT[analytics.attrition] --> KPI["analytics.dashboard (kpis only)"]
    ATT -. "workforce, career_moves (new), directory (new), viewer_record, direct_reports" .-> EMP[core_hr.employees]
    ATT -. "list_departments, get_department" .-> ORG[core_hr.organization]
    ATT -. monthly_totals .-> ATD[core_hr.attendance]
    ATT -. approved_between .-> LEV[core_hr.leave]
    ATT -. approved_costs .-> PAY[core_hr.payroll]
    ATT -. "rating_history (new), latest_ratings" .-> PERF[talent.performance]
    ATT -. succession_coverage .-> CAR[talent.career]
    ATT -. "publishes attrition_model.trained, retention_action.planned" .-> EVT[platform.events]
```

Skills intelligence (3.2.4) adds bulk functions to `talent.competencies` (`all_required_levels`, `assessed_on`) and `talent.learning` (`program_facts`), and one to `analytics.attrition` (`current_levels`, the risk level of each person in the active run). The attrition model does not depend on skills, so there is no cycle.

```mermaid
graph LR
    SK[analytics.skills] --> KPI["analytics.dashboard (kpis only)"]
    SK --> ATR["analytics.attrition (current_levels, new)"]
    SK -. "names, all_required_levels (new), all_employee_levels, assessed_on (new), required_levels, employee_levels" .-> COMP[talent.competencies]
    SK -. "program_facts (new)" .-> LRN[talent.learning]
    SK -. "latest_ratings" .-> PERF[talent.performance]
    SK -. "potential_ratings, list_paths, succession_coverage" .-> CAR[talent.career]
    SK -. "requisition_facts, open_internal_posting_for" .-> REC[talent.recruitment]
    SK -. "workforce, directory, viewer_record, direct_reports" .-> EMP[core_hr.employees]
    SK -. "list_departments, list_positions, position_out" .-> ORG[core_hr.organization]
    SK -. "publishes role.suggested" .-> EVT[platform.events]
```

Scenario analysis (3.2.5) uses the other analytics sub-modules only through their services: `planning` gives the measured history and the projection of every department (`measure`, `choose_plan`, new) and creates the plan of an accepted scenario (`create_plan`); `attrition` gives the active model with the feature values of the scored people (`model_view`, new); `skills` answers what trainings and hires do to skill coverage (`what_if`, new) and where scarce experts work (`scarce_experts`, new). Pay comes from `payroll.approved_costs` and is used for sums only.

```mermaid
graph LR
    SC[analytics.scenarios] --> PLAN["analytics.planning (measure, choose_plan, create_plan, list_plans)"]
    SC --> ATR["analytics.attrition (model_view, new)"]
    SC --> SKL["analytics.skills (what_if, scarce_experts, new)"]
    SC --> KPI["analytics.dashboard (kpis only)"]
    SC --> FC["analytics.planning.forecast (pure functions)"]
    SC -. "approved_costs" .-> PAY[core_hr.payroll]
    SC -. "list_departments, list_positions" .-> ORG[core_hr.organization]
    SC -. "names" .-> COMP[talent.competencies]
    SC -. "publishes scenario.submitted, scenario.decided" .-> EVT[platform.events]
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

Analytics owns the business figures and the workforce plans; all other figures are read live from Core HR and talent (AD-15, AD-19).

```mermaid
erDiagram
    business_figures {
        int year
        int month
        decimal revenue
        string note
        string updated_by_name
    }
    workforce_plans ||--o{ workforce_plan_targets : "department targets"
    departments ||--o{ workforce_plan_targets : ""
    workforce_plans {
        string name
        string status "draft, approved, archived"
        int horizon_months
        float revenue_growth_pct
        float productivity_change_pct
        float salary_increase_pct
        int salary_increase_month
        string note
        string created_by_name
        string approved_by_name
        datetime approved_at
    }
    workforce_plan_targets {
        int plan_id
        int department_id
        int headcount
    }
```

`(year, month)` is unique: one figure per month, which can be corrected later. Revenue is company-wide, so revenue-based indicators exist only for the whole company. Plan names are unique, at most one plan is approved, and a department has at most one target per plan.

Attrition prediction (3.2.3) stores its model runs, the scores of the active and the previous run, and retention actions (AD-20, AD-21):

```mermaid
erDiagram
    attrition_model_runs ||--o{ attrition_scores : "risk per person"
    employees ||--o{ attrition_scores : ""
    employees ||--o{ retention_actions : ""
    attrition_model_runs {
        string status "active, archived"
        date as_of
        string training_start
        string training_end
        int horizon_months
        int rows "person-months"
        int exits "voluntary"
        float intercept
        text coefficients "JSON: key, coefficient, mean, std"
        float auc
        float baseline_auc
        text calibration "JSON"
        text holdout "JSON: backtest"
        bool scores_deleted
        string trained_by_name
    }
    attrition_scores {
        int run_id
        int employee_id
        int department_id
        float probability "within the horizon"
        string level "low, medium, high"
        text factors "JSON: value and contribution per feature"
    }
    retention_actions {
        int employee_id
        string action_type
        date due_date
        string status "planned, done, cancelled"
        float risk "when planned"
        string note
        string outcome
        string created_by_name
    }
```

`(run_id, employee_id)` is unique. A run is saved with all its scores in one transaction (NFR-REL-04); scores of runs older than the previous one are deleted, the run's figures stay (NFR-PRV-09).

Skills intelligence (3.2.4) stores only decisions (AD-22, AD-23); levels and requirements stay in `talent.competencies`:

```mermaid
erDiagram
    competencies ||--o{ skill_targets : "demand"
    departments |o--o{ skill_targets : "optional scope"
    employees ||--o{ role_suggestions : ""
    positions ||--o{ role_suggestions : ""
    skill_targets {
        int competency_id
        int level "minimum level that counts"
        int people_needed
        date due_date
        int department_id "null: whole company"
        string note
        string created_by_name
    }
    role_suggestions {
        int employee_id
        int position_id
        int readiness "when suggested"
        string note
        string created_by_name
    }
```

`(competency_id, level, department_id)` identifies a target. Progress is calculated live: people at the level, people in a training that reaches it (requested or approved), people one level away.

Scenario analysis (3.2.5) stores the proposals and their decisions (AD-25); the simulated impact is calculated on every request (AD-24):

```mermaid
erDiagram
    workforce_scenarios ||--o{ workforce_scenario_changes : "has"
    workforce_plans |o--o{ workforce_scenarios : "starts from (null: approved)"
    workforce_plans |o--o| workforce_scenarios : "result plan"
    departments |o--o{ workforce_scenario_changes : "department, target"
    positions |o--o{ workforce_scenario_changes : "role of hires"
    competencies |o--o{ workforce_scenario_changes : "training"
    workforce_scenarios {
        string name UK
        text description
        string status "draft, submitted, accepted, rejected"
        int plan_id "null: the approved plan"
        int horizon_months
        float revenue_growth_pct "null: the plan's"
        float salary_increase_pct "null: the plan's"
        string created_by_name
        datetime submitted_at
        string decided_by_name
        text decision_note
        int result_plan_id
    }
    workforce_scenario_changes {
        int scenario_id
        int position "order"
        string kind "hire, reduce, freeze, transfer, raise, pay_equity, bonus, retention, training"
        int department_id "null: whole company"
        int target_department_id
        int position_id
        int competency_id
        int people
        float percent
        float amount
        int level
        string mode "attrition, layoff"
        string start_month
        string end_month
    }
```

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
    AI[ai] -- publish --> BUS
    BUS -- notify --> NOT[platform.notifications]
    BUS -- notify --> WF[ai.workflows]
    BUS -- notify --> TALS[talent.onboarding]
    BUS -- notify --> ANLS[analytics]
```

| Event | Publisher | Subscribers |
|---|---|---|
| `employee.hired` | core_hr | notifications (the manager), talent.onboarding (onboarding checklist) |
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
| `workforce_plan.approved` | analytics | notifications (HR and the other executives) |
| `attrition_model.trained` | analytics | notifications (managers whose direct reports newly reached a high risk; the other HR users) |
| `retention_action.planned` | analytics | notifications (the manager when HR planned it; HR when a manager did) |
| `role.suggested` | analytics | notifications (the employee; their manager when HR suggested it) |
| `scenario.submitted` | analytics | notifications (the executives, except the one who submitted) |
| `scenario.decided` | analytics | notifications (HR and the author of the scenario) |
| `document.verified` | ai | ai.workflows (sick leave from a medical report) |
| `workflow.step_assigned` | ai | notifications (the people who can decide) |
| `workflow.message` | ai | notifications (the people named in the workflow) |
| `workflow.finished` | ai | notifications (the requester) |
| `workflow.failed` | ai | notifications (the requester and HR) |
| `survey.published` | ai | notifications (everyone invited) |
| `award.given` | ai | notifications (the winner and their manager) |

A workflow definition can also name `employee.hired`, `employee.terminated`, `employee.manager_changed` or `leave.approved` as its start; the shipped workflows do not (AD-31).

### 4.3 Shared-Data Style

All modules store their data in a single database, which acts as the single source of truth for employee information. Each module owns its tables: it may write only to its own tables and reads other modules' data through their services.

### 4.4 Pipe-and-Filter Style

The attrition model (3.2.3, AD-20) is trained by a batch job built as a pipeline. Each filter is a function with plain data in and out; only *extract* touches the database, and only to read. The job runs when HR starts it (and in the demo seed); its result is stored by the service in one transaction.

```mermaid
graph LR
    DB[(Core HR and Talent<br/>services)] --> X[extract<br/>bulk reads]
    X --> A[anonymize<br/>pseudonyms, no age,<br/>gender or names]
    A --> F[facts<br/>monthly overtime, absence,<br/>pay vs peers, moves, ratings,<br/>team exits]
    F --> P[person-months<br/>features of the 1st day,<br/>voluntary exit in the month]
    P --> T[train<br/>L2 logistic regression]
    T --> V[validate<br/>grouped CV, baseline,<br/>backtest]
    V --> S[score<br/>risk and contributions<br/>of current employees]
    S --> ST[(attrition_model_runs,<br/>attrition_scores)]
```

The workforce forecast (3.2.2) is a pipeline of filters inside one request: *gather* (bulk service calls) → *measure* (attrition, hiring pace, lead time, availability, pay per head per department) → *project supply* → *derive demand* (objectives or targets) → *plan hires* → *capacity and costs* → *aggregate* for the scope → *protect* small groups → *recommend*. Each filter is a pure function or a small step of the service, so the attrition model of 3.2.3 can replace the attrition filter later.

Skills intelligence (3.2.4) is the same kind of request pipeline: *gather* (bulk reads of the catalog, levels, requirements, trainings and risk levels) → *scope* → *fit* every person to their role → *aggregate* per competency and department → *protect* small groups → *match* people with roles → *recommend* development → *compare* with the skill targets.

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

### 4.7 Workforce Forecast Request (Module 3)

How a forecast is calculated (FR-ANL-10…14, AD-18, AD-19). Like the dashboard it only reads; approving a plan is a separate, audited write that notifies HR through the event bus.

```mermaid
sequenceDiagram
    actor U as HR / executive
    participant API as planning router
    participant SVC as planning service
    participant CORE as core_hr services
    participant TAL as recruitment service
    participant BUSF as analytics.business
    participant F as forecast (pure functions)

    U->>API: GET /api/analytics/forecast?plan_id&department_id&horizon
    API->>SVC: forecast(user, department, plan, horizon)
    SVC->>SVC: plan: chosen, approved or historical trend
    SVC->>CORE: workforce (with signed hires and known leavers), departments, positions, seats
    SVC->>BUSF: revenue by month (history)
    SVC->>F: attrition per department (shrunk to the company rate), demand, supply, plan
    SVC->>CORE: approved leave, attendance totals, approved payroll costs
    SVC->>F: availability by calendar month, overtime FTE, cost per head, raises, revenue forecast
    SVC->>TAL: application and requisition facts (lead time, open seats)
    SVC->>SVC: aggregate for the scope, hide pay of groups under min_group_size, recommendations, backtest
    API-->>U: 200 forecast JSON (aggregates only)
```

### 4.8 Attrition Model Run and Risk Review (Module 3)

How HR trains a model and a manager acts on a risk (FR-ANL-15…20, AD-20, AD-21).

```mermaid
sequenceDiagram
    actor HR
    actor M as Manager
    participant API as attrition router
    participant SVC as attrition service
    participant PIPE as pipeline (filters)
    participant CORE as core_hr / talent services
    participant BUS as Event Bus
    participant DB as Database

    HR->>API: POST /api/analytics/attrition/models
    API->>SVC: train(actor)
    SVC->>PIPE: run(as_of = today)
    PIPE->>CORE: workforce, attendance totals, leave, payroll costs, career moves, ratings
    PIPE->>PIPE: anonymize → facts → person-months → train → validate → score
    PIPE-->>SVC: model, quality figures, scores (or "not enough history": nothing saved)
    SVC->>DB: new active run + scores, previous run archived, older scores deleted
    SVC->>BUS: publish attrition_model.trained
    BUS->>DB: notify managers with newly high-risk reports
    SVC->>DB: commit (all together)
    M->>API: GET /api/analytics/attrition/people (direct reports only, audited)
    M->>API: GET /api/analytics/attrition/people/{id} (factors, suggestions, audited)
    M->>API: POST /api/analytics/attrition/actions
    SVC->>BUS: publish retention_action.planned → HR notified
```

### 4.9 Skills Overview and Role Suggestion (Module 3)

How the skills view is calculated and how a match turns into a suggestion (FR-ANL-21…26, AD-22, AD-23).

```mermaid
sequenceDiagram
    actor HR
    actor E as Employee
    participant API as skills router
    participant SVC as skills service
    participant M as matching (pure functions)
    participant TAL as talent services
    participant ATR as analytics.attrition
    participant BUS as Event Bus
    participant DB as Database

    HR->>API: GET /api/analytics/skills?department_id
    API->>SVC: overview(user, department)
    SVC->>TAL: catalog, required levels of positions, assessed levels, open trainings and participants
    SVC->>ATR: current risk levels (active run)
    SVC->>M: fit per person, coverage per competency and department, bench, training impact, targets
    SVC->>SVC: scope, hide groups under min_group_size, alerts and recommendations
    API-->>HR: 200 aggregates only
    HR->>API: GET /api/analytics/skills/roles/{position}/matches (audited)
    HR->>API: POST /api/analytics/skills/suggestions
    SVC->>DB: role_suggestions + audit entry
    SVC->>BUS: publish role.suggested
    BUS->>DB: notify the employee (and the manager)
    E->>E: decides whether to apply to the internal job
```

### 4.10 Scenario Simulation and Decision (Module 3)

How a scenario is simulated and decided (FR-ANL-27…32, AD-24, AD-25).

```mermaid
sequenceDiagram
    actor HR
    actor X as Executive
    participant API as scenarios router
    participant SVC as scenarios service
    participant PL as analytics.planning
    participant SIM as simulation (pure functions)
    participant ATR as analytics.attrition
    participant SK as analytics.skills
    participant BUS as Event Bus
    participant DB as Database

    HR->>API: POST /api/analytics/scenarios/simulate (or GET /{id}/result)
    API->>SVC: simulate(spec)
    SVC->>PL: measure(plan, horizon): history and projection of every department
    SVC->>SIM: run(units, world) → baseline; run(..., levers) → first projection
    SVC->>ATR: model_view(): active model and feature values (sums only)
    SVC->>SIM: group_factor per department → exit-rate factors; run(..., effects) → scenario
    SVC->>SK: what_if(trainings, hires), scarce_experts()
    SVC->>SIM: each change alone, sensitivity runs
    SVC->>SVC: net impact, alerts, hide groups under min_group_size
    API-->>HR: 200 aggregates only
    HR->>API: POST /api/analytics/scenarios/{id}/submit
    SVC->>DB: status submitted + audit entry
    SVC->>BUS: publish scenario.submitted → notify the executives
    X->>API: POST /api/analytics/scenarios/{id}/decide {accept, note}
    SVC->>DB: status accepted / rejected + audit entry
    SVC->>BUS: publish scenario.decided → notify HR and the author
    HR->>API: POST /api/analytics/scenarios/{id}/plan
    SVC->>PL: create_plan(draft with the scenario's department targets)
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

For simple installation, the FastAPI application also serves the front end's static files. Because the front end only talks to the API, it can instead be served by any static web server or CDN. In a production setting, the API can run as several instances behind a load balancer with PostgreSQL as the database, which improves Performance and Reliability without code changes. With several instances, the background ticker of the workflows (AD-31) should run in only one of them (`tick_seconds: 0` in the others). The only outgoing connection is the one to the language model provider (HTTPS to Groq, or a server in the customer's network, AD-27).

### 5.2 Install Style

```
hrm/
├── backend/
│   ├── app/              # back-end source code, one package per module
│   ├── tests/            # automated tests, named after requirement IDs
│   ├── workflows/        # workflow definitions (YAML)
│   ├── scripts/          # evaluation of the HR Copilot
│   ├── config.yaml       # business rules and settings
│   ├── .env.example      # template for .env (provider key, not in git)
│   ├── seed*.py          # generate demo data (Core HR, talent, analytics, AI)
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
| Explainable statistical forecasting as pure functions (AD-18) | Testability, Usability, Modifiability |
| Plans stored with approval, forecasts calculated live (AD-19) | Reliability, Security |
| Attrition model as a pipe-and-filter batch job with stored runs (AD-20) | Performance, Reliability, Modifiability, Testability |
| Individual risks for HR and direct managers only, protected attributes excluded, human oversight (AD-21) | Data Privacy, Security |
| Skills intelligence calculated live with an explainable readiness score (AD-22) | Testability, Usability, Reliability |
| Skill targets and role suggestions stored; names for HR and direct managers only; suggestions decided by people (AD-23) | Data Privacy, Security, Usability |
| Scenario simulation on the forecast's measurement and models, as pure functions (AD-24) | Reliability, Testability, Modifiability, Usability |
| Scenarios as stored proposals decided by an executive; aggregates only (AD-25) | Security, Data Privacy, Usability |
| Language model gateway with interchangeable providers, fallback and offline rules (AD-26, AD-27) | Reliability, Modifiability, Data Privacy |
| Data minimisation, redaction and pseudonyms before a language model (AD-28, AD-35) | Data Privacy, Security |
| Policy search with BM25 and answers with sources (AD-29) | Usability, Performance, Testability |
| Tools by role and confirmation before every change (AD-30) | Security, Usability |
| YAML workflows on a persistent state machine (AD-31) | Modifiability, Reliability |
| Decision support on existing scores with human decisions (AD-32) | Data Privacy, Usability, Testability |
| Survey anonymity by data model (AD-33) | Data Privacy |
| Deterministic stand-in for the language model in tests (AD-34) | Testability |
| Secrets only from the environment or `.env` (AD-36) | Security |

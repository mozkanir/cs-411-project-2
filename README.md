# HRM – Human Resource Management System

CS411 Software Architecture, Project #2 (Bilkent University).

This repository contains the **platform** (users, roles, sign-in, audit log, notifications)
**Module 1 – Core HR** (organization, employees, attendance, leave, payroll and
self-service), **Module 2 – Talent** (competencies, recruitment, onboarding, performance, learning and career)
and **Module 3 – People Analytics**: 3.2.1, the **HR analytics dashboard**, 3.2.2,
**workforce planning & forecasting**, 3.2.3, **employee retention & attrition prediction**, 3.2.4,
**skills & talent intelligence**, and 3.2.5, **scenario analysis & decision support**, and
**Module 4 – AI-Powered HR Experience**: 4.2.1, the **HR Copilot**, 4.2.2, **workflow automation**, 4.2.3,
**decision support**, and 4.2.4, **employee engagement** (surveys and recognition).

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
│   ├── module4_walkthroughs.md  step-by-step guides for the AI features (demo)
│   ├── quality_attributes.md
│   └── stakeholders.md
├── backend/                  REST API (FastAPI + SQLAlchemy + SQLite)
│   ├── config.yaml           business rules: working hours, leave types, tax rates (NFR-MOD-01)
│   ├── .env.example          template for .env with the key of the language model provider
│   ├── pyproject.toml        dependencies (uv); requirements.txt is the pip equivalent
│   ├── workflows/            workflow definitions of Module 4 (YAML, NFR-MOD-09)
│   ├── scripts/              eval_copilot.py: compares language models for the HR Copilot
│   ├── app/
│   │   ├── main.py           application factory: routers, event subscriptions, static front end
│   │   ├── config.py, database.py, errors.py, pagination.py
│   │   ├── seed.py           demo data generator (calls seed_talent.py, seed_analytics.py and seed_ai.py)
│   │   ├── platform/         auth, users, audit, notifications, events, privacy, health
│   │   ├── core_hr/          Module 1
│   │   │   ├── organization/ departments and positions
│   │   │   ├── employees/    records, contracts, job history, qualifications, documents
│   │   │   ├── attendance/   check-in/out, corrections, work arrangements
│   │   │   ├── leave/        leave types, balances, requests
│   │   │   ├── payroll/      salary components, payroll runs, payslips, statutory report
│   │   │   ├── requests/     general HR requests
│   │   │   └── team/         the manager's team view
│   │   ├── talent/           Module 2 (see docs/talent_interface.md)
│   │   │   ├── competencies/ competency catalog, required and assessed levels
│   │   │   ├── recruitment/  requisitions, postings, careers page, applications, interviews, hiring
│   │   │   ├── onboarding/   onboarding and offboarding checklists (event subscriber)
│   │   │   ├── performance/  review cycles, goals, appraisals, 360° and continuous feedback
│   │   │   ├── learning/     trainings, enrollments, skill gaps and recommendations
│   │   │   └── career/       career paths, 9-box talent review, succession planning
│   │   ├── analytics/        Module 3
│   │   │   ├── dashboard/    HR analytics dashboard: scope and privacy (service.py), formulas (kpis.py)
│   │   │   ├── business/     monthly business figures (revenue) for productivity
│   │   │   ├── planning/     workforce plans and the forecast: models (forecast.py), measurement and recommendations (service.py)
│   │   │   ├── attrition/    attrition prediction: pipeline (pipeline.py), features and model (features.py, model.py), risks and retention actions (service.py)
│   │   │   ├── skills/       skills intelligence: gaps, matching and development (matching.py), targets and suggestions (service.py)
│   │   │   └── scenarios/    scenario analysis: simulation (simulation.py), impact, decision support and decisions (service.py)
│   │   └── ai/               Module 4
│   │       ├── llm/          gateway to the language model: clients, redaction, offline rules, prompts
│   │       ├── copilot/      HR Copilot: policy search, tools by role, actions with confirmation
│   │       ├── workflows/    workflow engine, background ticker, upload of medical reports
│   │       ├── decisions/    memos from existing scores, human decisions, oversight report
│   │       └── engagement/   anonymous surveys, recognition programs, engagement dashboard
│   └── tests/                automated tests (pytest)
│       ├── platform/         platform requirements
│       ├── core_hr/          Module 1 requirements
│       ├── talent/           Module 2 requirements
│       ├── analytics/        Module 3 requirements
│       ├── ai/               Module 4 requirements (no real language model)
│       ├── test_architecture.py   endpoint protection and module boundaries
│       └── test_performance.py    5,000-employee performance tests
└── frontend/                 HTML pages, assets/css/app.css, assets/js (Alpine.js; charts.js draws the SVG charts)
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

Open <http://localhost:8000>. On the first start the database named in `config.yaml` is created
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

To try the system with a realistic company, seed an **empty** database: 300 employees with
contracts and two years of turnover, a year of attendance, leave and overtime, salary components
and bonuses, approved payroll runs up to the month before last, HR requests, the Module 2 talent
data with two years of recruitment history, monthly revenue figures, and workforce plans (one approved,
one draft) with three signed hires and a resignation for next month, two attrition model runs
(last month's and today's) with retention actions, four strategic skill targets with a role suggestion, and four
workforce scenarios (one waiting for a decision, a draft, an accepted and a rejected one), and for Module 4 company policies,
workflow requests, recommendations, surveys and recognition programs. Exits, overtime, sick days, pay, raises and ratings are
generated so that people who leave show the usual warning signs before they go. The script refuses to
write to a database that already has employees.

```
cd backend
uv run python -m app.seed --database sqlite:///./demo.db
```

`config.yaml` uses this database (`database_url: "sqlite:///./demo.db"`). Seed it before the first start, or delete
the file and seed it again. All demo accounts use the password `demo12345`:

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

### Demo of the HR dashboard (Module 3)

Sign in as `hr@hrm.demo` or `executive@hrm.demo` and open **Analytics → HR dashboard**:

1. The KPI row shows headcount, rolling 12-month turnover (rising, driven by Sales), absenteeism,
   time to hire, labor cost and revenue per employee, each with its change, target status and a
   sparkline. *Needs attention* lists the indicators and departments above target, e.g. the
   overtime peak of the Engineering teams in the release month.
2. Choose **Sales** in the department filter (or click a department in the *Departments* tab) to
   drill down; choose **Executive Office** to see small-group figures hidden (NFR-PRV-08).
3. As `payroll@hrm.demo`, create and approve last month's payroll run, then reload the dashboard:
   labor cost moves to the new month. As the executive, enter last month's revenue under
   **Business figures**: revenue per employee and the labor cost share update.
4. Sign in as `manager@hrm.demo`: the same dashboard for the manager's own organization, without
   labor costs and revenue. **Export CSV** downloads the figures (the export is audited).

### Demo of workforce planning (Module 3, feature 3.2.2)

Sign in as `executive@hrm.demo` (or `hr@hrm.demo`) and open **Analytics → Workforce planning**:

1. The forecast follows the approved *Workforce plan* of next year (revenue +12 %, revenue per employee +5 %,
   a 20 % raise in January, targets for Backend, Sales and Operations). The KPI row shows the headcount with
   the plan against today, the required headcount, the hires needed (three people have already signed and
   start next month), the expected exits, next year's labor cost and its share of revenue.
2. *Recommended actions* say where to act: departments that must start recruiting now (Sales, after its high
   attrition), the hiring pace that must rise, teams whose overtime equals more than one full-time person,
   departments that need more planned seats, attrition that has risen against the year before, and labor cost
   that grows faster than revenue because of the January raise.
3. **Headcount**: the actual line continues as the plan; the grey band is the headcount without new hires
   (80 % range); the bridge on the right goes from today to the horizon. **Hiring plan**: per department the
   hires needed, signed hires, open seats, the pace and the date to start recruiting; click a row to drill down.
   **Capacity**: available full-time equivalents dip in the summer holidays. **Costs**: the January raise and the
   December bonuses are visible in the forecast. **Method** explains every formula and checks the exit forecast
   against the last year.
4. Choose **Historical trend** in the plan filter to compare with the trend, or the draft *Growth scenario*
   (prepared by HR). As the executive, open **Workforce plans** and approve the draft: it becomes the
   approved plan, the old one is archived and HR is notified. **Copy** an approved plan to change it.
5. Live data changes the forecast: as the recruiter, hire the applicant at the offer stage with a start date
   next month (signed hires rise); as the executive, enter last month's revenue (revenue forecast and cost
   share change). **Export CSV** downloads the forecast (audited).

### Demo of attrition prediction (Module 3, feature 3.2.3)

Sign in as `hr@hrm.demo` and open **Analytics → Attrition risk**:

1. The model card says what the risks are based on: trained today from about 2,900 person-months and
   30 voluntary exits of the last year; its AUC (about 0.83) is well above that of the department exit
   rates (about 0.66), and in the backtest most people who left in the last 3 months were among the 20 % it
   rated riskiest. *Since 1 …* shows how many people left after last month's run and how many it had flagged.
2. KPI tiles: expected voluntary exits against the last 12 months, the predicted attrition rate against the
   turnover target, people and high performers at high risk, open retention actions and the model's accuracy.
   *Needs attention*: high performers at risk without an action, a successor for Head of Backend at high
   risk, Backend (main factor: overtime) and Sales (colleagues who left) above the target.
3. **People at risk**: everyone in the scope, riskiest first, with the change since last month's run and the
   main reasons. Open the senior backend developer marked *★ High performer* and *Successor for Head of
   Backend*: heavy overtime, pay below peers in the same position, no raise for over three years. The panel
   shows every factor (raising or lowering the risk), suggested actions and the action form.
4. Sign in as `manager@hrm.demo`: a notification says someone in the team has a high risk. The page shows
   the manager's organization and only the direct reports, with pay as a factor but without numbers. Plan a
   *Compensation review* for the senior developer: HR is notified. (`employee@hrm.demo` has no access; the
   employee never sees a score.)
5. Back as HR: **Retention actions** lists the seeded actions (one overdue, one done with its outcome);
   complete one. **Departments** compares predicted and past attrition, **Drivers** shows how each factor
   changes the odds of leaving, **Model** explains the five pipeline steps, the calibration and the runs.
   **Retrain model** runs the pipeline again (about a second). As `executive@hrm.demo` the same page shows
   aggregates only. **Export CSV** has no names and is audited.

### Demo of skills & talent intelligence (Module 3, feature 3.2.4)

Sign in as `hr@hrm.demo` and open **Analytics → Skills intelligence**:

1. The card on top says what the figures rest on: the assessed skills of about 98 % of the people, five new
   hires not assessed yet and some assessments older than a year. KPI tiles: role readiness (the share of the
   required levels people hold, against the 85 % aim), people with skill gaps, short skills (Cloud & DevOps,
   System design), a thin bench (Employment law: one expert), scarce experts at high attrition risk and the
   skill targets on track.
2. *Needs attention*: Cloud & DevOps is short in Engineering, the Cloud & DevOps and Negotiation targets are
   behind, one of the three System design experts has a high attrition risk (the senior backend developer of
   the 3.2.3 story), Negotiation is short in Sales (new sales staff after the high turnover).
3. **Skill gaps**: the heatmap of departments × competencies, darker = more people below the level their role
   requires (hover for the figures, hatched = small group hidden). Click **System design**: levels, coverage per
   department, the experts (one with *High attrition risk*), the people furthest below and the trainings.
4. **Roles & matching**: the internal bench of open, requested and critical roles (green = ready now, blue =
   ready soon). Pick **Engineering Manager** (internal job open): people ranked by readiness with their gaps,
   rating, potential, *Next career step* and risk. The senior backend developer is ready now, a high
   performer and at risk: **Suggest** the role. The employee is notified and the manager is told.
   **Profile** shows a person's strengths, the roles that fit and the trainings that close the gaps.
5. **Development** ranks the actions: fill *Leadership essentials* and *Negotiation skills*, create a training
   for Employment law, mentoring in System design, fill Engineering Manager from inside, name a ready successor
   for Head of Backend. **Skill targets**: progress with the people in training; **New skill target** adds one.
6. Sign in as `manager@hrm.demo`: the same page for the Backend organization; matches only among the direct
   reports. As `executive@hrm.demo`: aggregates and targets, no names. **Export CSV** has no names and is audited.

### Demo of scenario analysis & decision support (Module 3, feature 3.2.5)

Sign in as `hr@hrm.demo` and open **Analytics → Scenario analysis** (figures are approximate: they depend on the
day the demo data was seeded):

1. *Backend capacity relief* (submitted by HR, waiting for the CEO) changes the approved plan: three Backend
   developers from February, pay lifted to at most 5 % below the position median, a Cloud & DevOps training. The
   verdict card shows the **net impact** over 12 months (somewhat worse than the plan, about ₺0.7–1.0M) and why:
   about ₺1.1M more labor cost, less revenue at risk, about 3 exits avoided, Backend overtime from about 11 to 4 h a
   person a month. *Decision support*: open the requisition by the date the lead time requires; the attrition
   model expects about half the voluntary exits in Backend (the overtime and pay of the 3.2.3 story); what each
   avoided exit still costs after the savings; Backend would exceed its planned seats.
2. Tabs: **Overview** (headcount, labor cost, revenue at risk and overtime against the plan; where the money goes),
   **Each change** (each change on its own as a diverging bar, with the interaction), **Departments** (plan → scenario
   with the model's effect), **Skills** (Cloud & DevOps is no longer short), **Sensitivity** (how the net impact moves
   with attrition, revenue growth, the cost of a hire, the revenue of unfilled work and the model's effects),
   **Compare scenarios** (the plan and all four scenarios, the best value of each measure marked ★), **Monthly
   figures** and **Method**.
3. Choose *Sales retention package* (draft) and **Edit**: remove the one-off bonus and click **Preview impact**: the
   net impact rises by about ₺0.4M (the model sees no effect of a bonus, so it is pure cost). **Save draft**, then
   **Submit for decision**: the executives are notified.
4. *Cost containment* (rejected) looks better on paper (a 12 % raise instead of 20 % saves about ₺17M of pay), but
   **Each change** shows that the company-wide freeze alone is about ₺10–12M worse (work left undone in 8 departments,
   attrition up, most in Sales) and an alert warns that the model cannot judge a smaller raise: the CEO's reason for
   the rejection. The system weighs the figures; people decide.
5. Sign in as `executive@hrm.demo`: a notification asks for a decision; **Accept** *Backend capacity relief* with a
   note (HR and the author are notified). Back as HR, *Operations automation* (accepted) → **Create workforce plan**:
   a draft plan with the scenario's department targets appears in **Workforce planning**, where an executive can
   approve it so the forecast follows the decision.
6. Build your own scenario with **New scenario**: hires (into a role), reductions (by attrition or layoffs), a hiring
   freeze, moving people or merging departments, a raise, a pay adjustment, a bonus, a retention programme or a
   training. **Export CSV** downloads a saved scenario's impact (audited). Managers and employees have no access.

### Demo of the AI features (Module 4)

A database that was seeded before Module 4 has no policies, workflows, memos or surveys. To seed it again, stop the
server and delete `backend/demo.db` (everything entered there is lost), then run the seed command above.

**Step-by-step guides for every feature** are in [docs/module4_walkthroughs.md](docs/module4_walkthroughs.md).

**Demo settings.** To show an escalation within about a minute, set `ai.workflows.tick_seconds: 10` in `config.yaml` and
`timeout: 1m` in the step `manager_approval` of `backend/workflows/equipment_access.yaml`, then restart the server. Only
new requests use the short deadline. Afterwards restore `30` and `2d` and restart again.

### Language model (Module 4)

**Groq (default).** Copy the template and fill in the key from <https://console.groq.com/keys>:

```
cd backend
copy .env.example .env          (Linux/macOS: cp .env.example .env)
```

```
GROQ_API_KEY=gsk_...
```

`backend/.env` is ignored by git; never commit it. You can set the environment variable `GROQ_API_KEY` instead; it
wins over the file. Restart the server after a change. **Without a key the AI features run in offline mode**: rules
and the policy search answer instead of a model, and the Copilot page says *Basic mode*. Nothing is sent anywhere.

**Other models.** All settings are in `config.yaml` under `ai.llm`; restart the server after a change:

| Key | Meaning |
|---|---|
| `provider` | `groq`, `local` (a server of your own) or `fake` (offline mode, even with a key) |
| `tasks.<task>.model` | the model for `copilot`, `extraction` (medical reports), `explanation` (memos) and `sentiment` (surveys) |
| `fallback_model` | used when the model of a task fails or no longer exists; `null`: none |
| `reasoning_effort` | per model, how much it thinks before it answers; models that are not listed get no such setting |
| `groq_base_url`, `local_base_url` | address of the server |
| `timeout_seconds`, `total_seconds` | time limit of one attempt and of all attempts together |
| `log_payloads` | `true` prints the redacted text that is sent to the model (development only) |

**On-premise.** Any server with the chat-completions protocol ("OpenAI-compatible") works, e.g. vLLM or
[Ollama](https://ollama.com). With Ollama and a small Qwen model (about 7 GB):

```
ollama pull qwen3.5:9b
ollama serve                    (not needed if the Ollama app is running)
```

Change these keys in `config.yaml`, and leave the others as they are:

```yaml
ai:
  llm:
    provider: local
    local_base_url: "http://localhost:11434/v1"
    tasks:
      copilot: {model: "qwen3.5:9b", max_output_tokens: 700}
      extraction: {model: "qwen3.5:9b", max_output_tokens: 700}
      explanation: {model: "qwen3.5:9b", max_output_tokens: 700}
      sentiment: {model: "qwen3.5:9b", max_output_tokens: 1500}
    fallback_model: null
    reasoning_effort: {"qwen3.5:9b": "none"}
    timeout_seconds: 60
    total_seconds: 90
```

The longer time limits are for the first question, when Ollama loads the model, and for computers without a GPU.
`qwen3.8:27b` (about 18 GB) is the same model family and size as the default on Groq. No key is needed, and no text
leaves your network; this is the recommended setup for real medical reports.

### Configuration

Business rules live in `backend/config.yaml`: the standard working day, the default leave
types and their yearly entitlements, the income tax, social security and overtime rates, the
talent rules, the analytics targets, minimum group size and absence leave types, and the forecasting settings
(history period, horizon, range, attrition weighting of small departments, hiring pace warning) and the
attrition model (training period, risk horizon, risk bands, penalty, folds, minimum exits, exit reasons that
are not voluntary), skills intelligence (readiness bands, expert level, minimum experts, shortage threshold,
readiness aim, age of a stale assessment) and scenario analysis (cost of a hire and of a layoff in months of pay,
training cost, overtime absorption, revenue lost to unfilled work, maximum changes, sensitivity ranges).
The `ai` section has the language model (see above), the Copilot, the workflow ticker, decision support and the minimum
number of survey responses.
Secrets are read from environment variables or `backend/.env`: `HRM_SECRET_KEY`, `HRM_ENCRYPTION_KEY`,
`HRM_ADMIN_PASSWORD` and `GROQ_API_KEY`.

## Running the tests

```
cd backend
uv run pytest                    # all tests
uv run pytest -m "not perf"      # without the 5,000-employee performance tests
uv run pytest tests/core_hr      # one area
uv run pytest tests/talent       # Module 2
uv run pytest tests/analytics    # Module 3
uv run pytest tests/ai           # Module 4 (never calls a real language model)
```

Test names start with the requirement they verify, e.g.
`test_fr_core_11_draft_is_recalculated_and_approved_run_is_locked` (NFR-TST-01).

### Evaluating the HR Copilot

This script asks a real language model 25 fixed questions (policies, own data, unanswerable questions, data of other
people, prompt injection and actions) and measures how many answers are correct, the response times and the tokens per
second. It uses a fictional company in memory, never your database.

```
cd backend
uv run python -m scripts.eval_copilot --offline      # dry run with the offline rules, sends nothing
uv run python -m scripts.eval_copilot                # the Copilot's model and the fallback model of config.yaml
```

| Option | Meaning |
|---|---|
| `--model NAME` | evaluate this model of the configured provider instead; repeat it to compare several |
| `--delay SECONDS` | pause between questions (default 15, for the rate limit of Groq's free plan; use 0 for your own server) |
| `--output FILE` | the Markdown report (default `copilot_evaluation.md` in the current folder; an existing file is overwritten) |

With the default pause, two models take about a quarter of an hour. Run it again after changing a model or a prompt.

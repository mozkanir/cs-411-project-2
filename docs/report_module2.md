# Module 2 – Talent Acquisition & Development

*Author: İbrahim Enes Yılmaz. This section covers Module 2 of our HRM product. It builds on the
shared platform and on Module 1 (Core HR), and follows the same architecture, conventions and
requirement IDs as the rest of the report.*

---

## 1. Scope

Module 2 helps a company **attract, hire, develop, evaluate and keep** its people. The project
description lists five features. Each one became a sub-module of the `talent` package. A sixth,
shared sub-module holds the competency catalog that the other five use.

| Feature (project description) | Sub-module | What a user can do |
|---|---|---|
| — (shared) | `talent.competencies` | Keep one catalog of skills with levels 1–5, the levels each position needs, and the levels each employee has |
| 2.2.1 Recruitment & ATS | `talent.recruitment` | Request a hire, publish a job, apply on a public careers page, screen and rank applicants, run interviews with scorecards, hire |
| 2.2.2 Onboarding & Offboarding | `talent.onboarding` | Get a checklist automatically when someone joins or leaves, with tasks for HR, IT, the manager and the employee |
| 2.2.3 Performance & Goals | `talent.performance` | Run review cycles, set weighted OKR/KPI goals, write self- and manager appraisals, collect anonymous 360° feedback, give continuous feedback |
| 2.2.4 Learning & Development | `talent.learning` | Publish trainings, enroll with manager approval, record completion and certificates, see skill gaps and recommended trainings |
| 2.2.5 Career & Succession | `talent.career` | Define career paths, see the next career step and how ready you are, place people on a 9-box grid, plan successors for critical positions |

**In numbers:** 18 functional and 7 non-functional requirements, 6 sub-modules with about 5,000
lines of Python, 13 web pages, and 45 automated tests. All 179 tests of the whole system pass.

---

## 2. Stakeholders of Module 2

The full stakeholder list is in the shared stakeholder section. The table below shows only how
each stakeholder takes part in Module 2.

| Stakeholder | What they expect from Module 2 | What they contribute |
|---|---|---|
| Candidate (external) | A simple way to apply, a clear status, and safe handling of their CV | CV, skills, interview time |
| Recruiter | One pipeline for all applicants, a fair ranking, structured interviews | Publishes jobs, moves applicants, schedules interviews, hires |
| Line manager | Fast hiring for the team, an easy review process, a view of the team's talent | Opens requisitions, interviews, sets goals, rates performance and potential, approves trainings |
| Employee | Fair reviews, honest but safe feedback, visible growth paths, trainings | Goals, self-appraisal, 360° answers, internal applications |
| HR specialist | Standard processes, a full picture of the company, less manual work | Approves requisitions, defines templates, catalogs, cycles, trainings and succession plans |
| IT administrator | A clear list of accounts to create or remove | Completes the IT tasks of onboarding and offboarding checklists |
| Executive | Confidence that key roles are covered | Reads the 9-box grid and the succession plan |
| Data Protection Officer | Lawful handling of applicant and review data (KVKK / GDPR) | Defines the retention period and the anonymity rules |

---

## 3. Requirements

### 3.1 Functional requirements

Each requirement is verified by at least one automated test whose name starts with its ID
(NFR-TST-01). The full wording of each requirement is in `docs/requirements.md`.

| ID | Requirement (short) | Tests |
|---|---|---|
| FR-TAL-01 | Managers request seats; another HR user approves; recruiters publish an internal/external posting | 3 |
| FR-TAL-02 | Candidates browse a public careers page, apply with a CV and skills, follow their status | 2 |
| FR-TAL-03 | Every application gets a match score; recruiters sort and filter by it | 2 |
| FR-TAL-04 | Applications move through configured pipeline stages; every change is recorded | 2 |
| FR-TAL-05 | Interviews with a panel; each interviewer submits a scorecard | 3 |
| FR-TAL-06 | Hiring creates the employee in Core HR and closes the requisition when it is full | 2 |
| FR-TAL-07 | HR defines onboarding and offboarding templates | 1 |
| FR-TAL-08 | Checklists start automatically on hire / termination; HR sees progress and overdue tasks | 5 |
| FR-TAL-09 | Review cycles and weighted OKR / KPI goals with progress | 2 |
| FR-TAL-10 | Self-appraisal and the manager's final rating | 2 |
| FR-TAL-11 | 360° feedback, shown only aggregated | 1 |
| FR-TAL-12 | Continuous feedback (recognition, development notes) | 1 |
| FR-TAL-13 | Competency catalog, required levels per position, assessed levels per employee | 3 |
| FR-TAL-14 | Trainings with enrollment, approval, completion and certificates | 3 |
| FR-TAL-15 | Skill gaps and recommended trainings | 1 |
| FR-TAL-16 | Career paths, next steps, internal applications through the same pipeline | 4 |
| FR-TAL-17 | Potential ratings and the 9-box grid with high potentials | 2 |
| FR-TAL-18 | Critical positions and successors with readiness | 1 |

### 3.2 Non-functional requirements of Module 2

The customer asked for security, data privacy, performance and reliability. Module 2 adds its own
measurable targets for these, plus one for modifiability.

| ID | Quality attribute | Requirement | How it is met | Test |
|---|---|---|---|---|
| NFR-SEC-05 | Security | Public endpoints show only open external jobs; CVs are PDF/Word, ≤ 5 MB, stored under random names | Only two read-only endpoints are public; random file names | `test_nfr_sec_05_…` |
| NFR-PRV-05 | Data privacy | Recruiters never see salaries; applicants see only their own applications | Core HR access rules; applicant view has no score or notes | `test_nfr_prv_05_…` |
| NFR-PRV-06 | Data privacy | 360° results only aggregated, from 3 answers, never with names | Threshold check in the service layer | `test_fr_tal_11_and_nfr_prv_06_…` |
| NFR-PRV-07 | Data privacy | Rejected applicants are anonymized after 12 months | Runs at start-up and on demand | `test_nfr_prv_07_…` |
| NFR-PERF-03 | Performance | Applicant list < 1 s with 10,000 applications | Indexed, paginated query | `test_nfr_perf_03_…` (measured: 4 queries in 0.12 s in total) |
| NFR-REL-03 | Reliability | A hire is all-or-nothing (employee, application, requisition, onboarding) | One database transaction (AD-9) | `test_nfr_rel_03_…` |
| NFR-MOD-02 | Modifiability | Pipeline stages, scorecard criteria, retention period and thresholds without code changes | `talent:` section of `config.yaml` | `…pipeline_stages_come_from_configuration`, `…high_potential_needs_the_configured_rating` |

---

## 4. Architecture

Module 2 does not introduce a new architecture. It plugs into the system architecture (modular
monolith, layered modules, REST API, event bus). This was a deliberate choice: four people build
four modules at the same time, so every module must follow the same rules.

### 4.1 Module views

**Decomposition.** The `talent` package has six sub-modules (Section 1). Each has the same five
files as every Core HR module: `router.py` (HTTP), `service.py` (business rules), `repository.py`
(queries), `models.py` (tables) and `schemas.py` (request and response formats).

**Uses.** The diagram shows which sub-module needs which other one. Solid arrows stay inside
Module 2. Dashed arrows go to Core HR, and only through its services or events.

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

There are no cycles, so the sub-modules could be built one after another, and the order of the
arrows was also the order of our implementation. An automated architecture test fails if any
Module 2 file imports a Core HR `repository` or `models` file (AD-3). Module 2 tables point to Core HR
tables only by foreign key; names are read through Core HR services.

**Layered.** Requests always go `router → service → repository`. All rules (who may see what,
allowed stage changes, the anonymity threshold) live in `service.py`, so no new endpoint or page
can skip them.

**Data model.** Module 2 adds 25 tables (ER diagram in `docs/architecture.md`, section 3.7).
Two design choices are worth noting:
- **Copies of names.** Tables keep a copy of names that are shown in lists (for example
  `requested_by_name`), so a list never needs a join across modules.
- **History instead of overwriting.** Stage changes and potential ratings are kept as history.
  Only the latest potential rating counts in the 9-box grid.

### 4.2 Component & Connector views

**Client-server (multi-tier).** The careers page is a new client of the same REST API. It is the
only client used by people outside the company, so it may call only two public, read-only
endpoints. Applying requires a candidate account.

**Publish-subscribe.** Module 2 both listens to and publishes events.

| Event | Published by | Reaction |
|---|---|---|
| `employee.hired` / `employee.terminated` | Core HR | `talent.onboarding` creates an onboarding / offboarding checklist |
| `requisition.submitted`, `requisition.decided` | recruitment | HR / the manager is notified |
| `application.submitted`, `application.stage_changed` | recruitment | Recruiters / the applicant are notified |
| `interview.scheduled`, `candidate.hired` | recruitment | Interviewers and the applicant are notified; Module 3 can count hires |
| `checklist.created`, `checklist.task_assigned` | onboarding | HR and each task owner are notified |
| `review.completed`, `feedback.requested`, `feedback.given` | performance | The employee / reviewer is notified; Module 3 can use ratings |
| `enrollment.requested`, `enrollment.decided` | learning | The approver / employee is notified |

**Runtime view of a hire.** This is the most important interaction of Module 2. Three modules
take part, and all of their changes are saved in one transaction:

```mermaid
sequenceDiagram
    actor R as Recruiter
    participant REC as recruitment service
    participant EMP as core_hr.employees service
    participant BUS as Event Bus
    participant ONB as talent.onboarding
    participant DB as Database
    R->>REC: hire(application, start date)
    REC->>DB: application = hired, requisition seat filled (not committed)
    REC->>EMP: create_employee(...)
    EMP->>DB: employee, account, job history
    EMP->>BUS: publish employee.hired
    BUS->>ONB: create onboarding checklist and tasks
    EMP->>DB: commit – everything above together
    REC->>BUS: publish candidate.hired (notification)
```

### 4.3 Allocation views

- **Deployment.** Module 2 runs inside the same application process and database as the rest of
  the system. There is nothing extra to install. Uploaded CVs go to the same uploads volume as
  personnel documents, under `uploads/cv/`.
- **Install.** The files are `backend/app/talent/<sub-module>/`, the tests in
  `backend/tests/talent/`, the pages in `frontend/`, and the demo data in `backend/app/seed_talent.py`.
- **Work assignment.** Module 2 (backend, pages, tests and documents) is owned by İbrahim Enes
  Yılmaz. Shared files (`main.py`, `shell.js`, notification handlers) received only small,
  additive changes, to keep merges simple.

### 4.4 Architectural and design patterns

| Pattern | Where in Module 2 | Why |
|---|---|---|
| Modular monolith | `talent` is one module of the single application | Fast in-process calls and simple transactions (the atomic hire depends on this) |
| Layered | router → service → repository in every sub-module | Rules in one place; services are testable without HTTP |
| Publish-subscribe | Onboarding listens to Core HR events; all notifications | Core HR does not need to know that onboarding exists |
| Client-server / API-first | Careers page, staff pages and external systems use one REST API | One entry point, so security checks are written once |
| Strategy (design) | `Screener` interface for the match score | The rule-based score can be replaced by an AI screener (Module 4) |
| State machine (design) | Pipeline stages with allowed transitions | Invalid moves are impossible from any client |

### 4.5 Decisions and rationale

| Decision | Rationale | Trade-off we accept |
|---|---|---|
| **AD-9** Hiring calls the Core HR service in one transaction | Core HR stays the single source of truth and keeps its own rules (seat limits, account creation); a hire is never half-done | Recruitment depends on Core HR publishing the event before its commit; a test protects this |
| **AD-10** Onboarding is an event subscriber | Any hire (by HR directly or by a recruiter) starts onboarding the same way; new reactions need no Core HR change | If the subscriber fails, the hire is still saved; HR can start the checklist by hand |
| **AD-11** One pipeline for external and internal applicants | Less code, one set of rules and tests, one screen for recruiters | Some application fields are optional |
| **AD-12** One shared competency catalog | Match scores, skill gaps, career readiness and Module 3 analytics all use the same scale | The catalog's interface must stay stable |
| **AD-13** Screening behind a Strategy | A simple, explainable score now; AI later, with no change to recruitment code | The rule-based score sees listed skills, not the CV text |
| **AD-14** State machine and service-layer privacy rules | Invalid stage changes and privacy leaks cannot happen through any client | Changing the stages needs a restart |

---

## 5. Implementation

### 5.1 What the product looks like

*(Screenshots to add: see the list at the end of this section.)*

- **Careers and applying (FR-TAL-02).** The public careers page lists open external jobs with
  their required skills. A candidate signs up, rates themselves on each required skill, uploads
  a CV and follows the status on "My applications". The status labels are friendly ("In review",
  "Not selected"), and the applicant never sees the score. *[Figure M2-1, M2-2]*
- **Recruitment (FR-TAL-01, 03–06).** Managers open requisitions; HR approves them; recruiters
  publish them. The pipeline board shows one column per stage with each applicant's match score.
  The application page explains the score competency by competency, with bars and the required
  level. From there the recruiter moves the applicant forward, schedules interviews, reads
  scorecards and hires. *[Figure M2-3, M2-4]*
- **Onboarding (FR-TAL-07, 08).** Hiring someone creates their checklist instantly. Every user
  sees "My tasks"; HR sees progress bars and overdue counts for all checklists. *[Figure M2-5]*
- **Performance (FR-TAL-09–12).** Employees track weighted goals with progress bars and write a
  self-appraisal. Managers complete reviews for their team. 360° results appear only from three
  answers, with comments in random order and no names. *[Figure M2-6]*
- **Learning (FR-TAL-14, 15).** The skills page shows the gaps for the current or a target
  position, with trainings ranked by how much of the gap they close. *[Figure M2-7]*
- **Career & succession (FR-TAL-16–18).** Employees see their next career steps with readiness
  and an "apply" link when an internal job is open. Managers, HR and executives see the 9-box
  grid. The succession page marks critical positions without a ready successor as "At risk".
  *[Figure M2-8, M2-9]*

### 5.2 Important code excerpts

**(a) The atomic hire – FR-TAL-06, NFR-REL-03, AD-9.** Recruitment changes its own rows first but
does not commit. It then calls the Core HR service, which creates the employee, publishes
`employee.hired` (onboarding adds its checklist here) and commits. Any error before that commit
leaves the session uncommitted, so nothing at all is saved.

```python
# backend/app/talent/recruitment/service.py
_change_stage(db, user, application, HIRED, f"Start date {data.start_date}", publish=False)
req.filled += 1
if req.filled >= req.seats:
    req.status = RequisitionStatus.CLOSED
    application.posting.status = PostingStatus.CLOSED
db.flush()
...
if application.internal:                       # AD-11: same pipeline, different last step
    employee = employees.update_employee(db, user, application.employee_id, changes)  # commits
else:
    employee, password = employees.create_employee(db, settings, user, new)          # commits
```

**(b) Onboarding as a subscriber – FR-TAL-08, AD-10.** The whole connection between Core HR and
onboarding is these few lines. Core HR never imports onboarding.

```python
# backend/app/talent/onboarding/handlers.py
def on_employee_hired(db, actor, employee_id, **_):
    service.create_for_employee(db, actor, employee_id, ChecklistKind.ONBOARDING)

def register(bus: EventBus) -> None:
    bus.subscribe("employee.hired", on_employee_hired)
    bus.subscribe("employee.terminated", on_employee_terminated)
```

**(c) The match score as a Strategy – FR-TAL-03, AD-13.** For the set $R$ of competencies a
position requires, with required level $r_c$ and the applicant's level $a_c$ (0 when missing):

$$
\text{score} \;=\; \frac{100}{|R|}\sum_{c \in R} \frac{\min(a_c,\; r_c)}{r_c}
$$

Extra skill above the required level earns no extra credit, so one strong skill cannot hide a
missing one. The same formula gives an employee's readiness for a career step (FR-TAL-16).

```python
# backend/app/talent/recruitment/screening.py
class RuleBasedScreener:
    def score(self, applicant: dict[int, int], required: dict[int, int]) -> float | None:
        if not required:
            return None
        credit = sum(min(applicant.get(cid, 0), level) / level for cid, level in required.items())
        return round(100 * credit / len(required), 1)

def set_screener(screener: Screener) -> None:   # Module 4 can plug in an AI screener here
```

**(d) The pipeline as a state machine – FR-TAL-04, AD-14, NFR-MOD-02.** The open stages come from
`config.yaml`. An application only moves forward or is rejected; `hired` and `rejected` are final.

```python
def next_stages(settings: Settings, stage: str) -> list[str]:
    if stage in FINAL_STAGES:
        return []
    stages = open_stages(settings)
    later = stages[stages.index(stage) + 1:] if stage in stages else []
    return [*later, REJECTED]
```

**(e) 360° anonymity – FR-TAL-11, NFR-PRV-06.** Nothing is shown below the threshold. Each group
(peers, direct reports, manager) must also reach the threshold on its own. Otherwise a single
manager's rating could be read from the "manager" group. Comments are shuffled so their order
gives nothing away.

```python
visible = len(answered) >= threshold
if visible:
    for relationship in Relationship:
        members = [r for r in answered if r.relationship_ == relationship]
        if len(members) >= threshold:
            groups.append(GroupResult(...))
    random.shuffle(strengths)  # the order must not reveal who wrote what
```

**(f) Completing a training – FR-TAL-14, AD-12.** One action updates three things in one
transaction: the enrollment, the competency levels, and the certificate in Core HR's
qualifications. The certificate is stored only once, in Core HR.

```python
enrollment.status, enrollment.completed_at = EnrollmentStatus.COMPLETED, utcnow()
for item in program.competencies:
    competencies.raise_level(db, enrollment.employee_id, item.competency_id, item.level_gained, actor)
if program.certificate_name:
    employees.add_qualification(db, actor, enrollment.employee_id, qualification)  # commits everything
```

**(g) The 9-box grid – FR-TAL-17.** Ratings 1–2 count as low performance, 3 as medium and 4–5 as
high. The box number runs from 1 (low/low) to 9 ("Star").

```python
def _perf_level(rating):
    return 0 if rating <= 2 else 1 if rating == 3 else 2

def _box(rating, potential):
    perf, pot = _perf_level(rating), LEVEL[potential]
    return pot * 3 + perf + 1, BOX_LABELS[(pot, perf)]
```

---

## 6. Testing

**Approach.** Tests call the real REST API with an in-memory database, signed in as real roles
(candidate, recruiter, manager, HR, executive, admin). So a test checks the same behavior a user
triggers through a page, including the access rules. Each test name starts with the requirement
it verifies.

**Coverage.** The 45 Module 2 tests cover all 18 functional and all 7 Module 2 non-functional
requirements (table in Section 3). Some examples of what they check:

- **Privacy and access.** A recruiter receives 403 for salary data. A colleague receives 403 for
  someone else's goals. An employee never sees a half-finished manager rating, even if the
  database holds one.
- **Reliability.** A hire that Core HR refuses (no free seat) leaves the application, the
  requisition and the onboarding tables exactly as they were.
- **Rules.** Backward stage moves, a second application, approving your own requisition and
  overbooking a training are all refused.
- **Performance.** 10,000 applications: sorting by score, filtering, searching and paging take
  0.12 s in total, against a limit of 1 s per query.

**Architecture tests** (shared with the team) also run on Module 2. Every new endpoint must reject
anonymous users, except the two public careers endpoints. No talent file may import Core HR
internals.

**Result.** `uv run pytest` → **179 passed** (whole system), of which 45 are Module 2 tests.

---

## 7. Comparison with products on the market

We compared Module 2 with four well-known products: two recruiting/HR products for mid-size
companies and two enterprise suites. The information comes from the vendors' public pages
(December 2026). Our product is a student project, so the goal is to see where our design matches
industry practice and what is missing. We are not claiming parity.

| Capability | **Our HRM (Module 2)** | Greenhouse | BambooHR | SAP SuccessFactors | Workday |
|---|---|---|---|---|---|
| Requisitions with approval | ✓ | n/c | ✓ requisition management | n/c | n/c |
| Careers page and applying | ✓ public page | ✓ easy applications | ✓ job boards, career pages | n/c | ✓ (Workday Recruiting) |
| Structured interviews / scorecards | ✓ configurable criteria | ✓ interview kits and scorecards | ✓ candidate ratings and notes | n/c | n/c |
| Candidate screening | Rule-based, explainable score | AI summaries, talent-pool filters | Keyword filters | n/c | Skills-based matching |
| Onboarding / offboarding checklists | ✓ automatic from events | ✓ onboarding plans and tasks | ✓ checklists, e-forms | n/c | n/c |
| Goals, reviews, continuous feedback | ✓ OKR/KPI, self + manager, notes | — (recruiting product) | ✓ reviews, goals, feedback | ✓ performance reviews | n/c |
| 360° feedback with anonymity threshold | ✓ 3 answers, also per group | — | Feedback tools | n/c | n/c |
| Learning with skill-gap recommendations | ✓ rule-based | — | n/c | ✓ development and mentoring | ✓ personalized learning (AI) |
| Skills catalog | 18 competencies, levels 1–5 | — | n/c | Skills-driven planning | ✓ 73,000+ skills ontology |
| 9-box and succession planning | ✓ | — | Career development planning | ✓ 9-box "matrix grid", succession plans | ✓ talent reviews |
| Internal mobility / career paths | ✓ same pipeline, readiness % | — | n/c | ✓ career development | ✓ Career Hub talent marketplace |
| Job-board distribution, calendar scheduling | ✗ | ✓ job ad distribution, self-scheduling | ✓ posting to job boards | n/c | n/c |
| Analytics and reports | Via Module 3 | ✓ | ✓ custom reports, dashboards | n/c | ✓ Prism Analytics |

*✓ = offered; — = outside the product's focus; ✗ = not offered by us; n/c = not checked in the public
sources we used (the product may still offer it).*

**What the comparison shows.**
- **Our design matches industry practice in the core.** Greenhouse is built around structured
  interview kits and scorecards. SAP SuccessFactors uses the 9-box ("matrix grid") to identify
  high potentials and then feeds them into succession plans. Workday builds recruiting, learning
  and internal mobility on one skills foundation. Our shared competency catalog (AD-12) follows
  the same idea at a much smaller scale.
- **Our strengths for this scope:**
  - Every number has an explanation: match score, readiness and recommendations come from one
    simple formula.
  - Privacy rules are enforced in code and covered by tests.
  - Onboarding starts automatically from events, with no manual step.
- **What we are missing:**
  - Integrations: job boards, calendar scheduling, e-signature.
  - AI features: screening and recommendations. Our Strategy interface (AD-13) leaves room for
    them, and they are planned for Module 4.
  - Scale of the skills data: Workday's ontology has tens of thousands of skills; our catalog has 18.

---

## 8. Limitations and future work

- **Scheduling.** Interview times are typed by hand; a calendar integration would remove
  double-booking.
- **Screening.** The match score uses only the skills the applicant lists. Reading the CV text is a
  good first task for the AI module, which can plug in through `register_screener`.
- **Retention.** Anonymization runs at start-up and on demand. A scheduled daily job would be
  better in production.
- **Scale.** SQLite was enough for 10,000 applications in our test. A multi-instance deployment
  would use PostgreSQL, which needs only a configuration change.

---

### Screenshot list (to capture from the running demo)

| Figure | Account | Page and state |
|---|---|---|
| M2-1 | signed out | `careers.html` with the job cards |
| M2-2 | `candidate@hrm.demo` | `my-applications.html` with the upcoming interview |
| M2-3 | `recruiter@hrm.demo` | Recruitment → Pipeline board for Backend Developer |
| M2-4 | `recruiter@hrm.demo` | `application.html` of the Offer-stage applicant (skill bars, scorecards) |
| M2-5 | `hr@hrm.demo` | Onboarding → Checklists with progress bars and overdue counts |
| M2-6 | `employee@hrm.demo` | Performance → My review (goals and visible 360° results) |
| M2-7 | `employee@hrm.demo` | Skills page with a target position, its gaps and recommended trainings |
| M2-8 | `hr@hrm.demo` | Career → Talent review (9-box grid) |
| M2-9 | `hr@hrm.demo` | Career → Succession with "At risk" positions |

**Sources for Section 7:** Greenhouse ([interviewing & decision-making](https://www.greenhouse.com/interviewing-decision-making),
[features](https://www.greenhouse.com/features)); BambooHR ([platform overview](https://bamboohr.com/llms.txt),
[business.com review](https://www.business.com/hr-software/bamboohr/)); SAP SuccessFactors
([matrix grid reports](https://userapps.support.sap.com/sap/support/knowledge/en/2536013),
[Succession & Development](https://www.sap.com/mena/products/hcm/succession-development.html)); Workday
([Skills Cloud](https://www.workday.com/en-us/pages/cb/workday-skills-cloud.html),
[Skills Cloud datasheet](https://www.workday.com/content/dam/web/uk/documents/datasheets/Workday-Skills-Cloud-Datasheet-en-GB.pdf)).

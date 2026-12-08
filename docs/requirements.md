# Requirements

This section defines the functional and non-functional requirements of the HRM system. Every requirement has a unique ID, and each automated test refers to the ID of the requirement it verifies.

**ID scheme:**

| Prefix | Scope |
|---|---|
| `FR-PLT-xx` | Platform (cross-cutting functions shared by all modules) |
| `FR-CORE-xx` | Module 1 – Core HR & Workforce Administration |
| `FR-TAL-xx` | Module 2 – Talent Acquisition & Development |
| `FR-ANL-xx` | Module 3 – People Analytics & Workforce Intelligence |
| `FR-AI-xx` | Module 4 – AI-Powered HR Experience & Process Automation |
| `NFR-<QA>-xx` | Non-functional requirements, grouped by quality attribute (see [quality_attributes.md](quality_attributes.md)) |

The **Feature** column refers to the feature numbering in the project description. The **Role** column lists the system roles (see [stakeholders.md](stakeholders.md)) that perform or use the function.

---

## 1. Functional Requirements

### 1.1 Platform

Platform requirements are cross-cutting and do not belong to a single feature of the project description, so this table has no Feature column.

| ID | Requirement | Role |
|---|---|---|
| FR-PLT-01 | Users shall log in with email and password and log out; candidates shall register their own account from the careers page. | all |
| FR-PLT-02 | After login, the system shall show a dashboard and navigation menu tailored to the user's role, hiding functions the user is not authorized to use. | all |
| FR-PLT-03 | Users shall change their password; administrators shall reset a user's password. | all, admin |
| FR-PLT-04 | Administrators shall create, deactivate and reactivate user accounts and assign one or more roles to each user. | admin |
| FR-PLT-05 | The system shall record security-relevant and personal-data events (login, failed login, viewing or changing sensitive data, approvals) in an audit log; administrators shall search and filter this log. | admin |
| FR-PLT-06 | The system shall send in-app notifications to users about events concerning them (e.g. request approved, new task assigned), and users shall mark them as read. | all |

### 1.2 Module 1 – Core HR & Workforce Administration

| ID | Feature | Requirement | Role |
|---|---|---|---|
| FR-CORE-01 | 1.2.1 | HR shall create, view, update and deactivate employee profiles (personal info, contact info, department, position, hire date). | hr |
| FR-CORE-02 | 1.2.1 | The system shall store employment contracts (type, start/end date, salary) and automatically record job history when an employee's position or department changes. | hr |
| FR-CORE-03 | 1.2.1 | HR shall record employee qualifications (education, certificates) and upload digital personnel documents to the employee record. | hr |
| FR-CORE-04 | 1.2.2 | HR shall manage departments as a hierarchy (parent department) and job positions within departments. | hr |
| FR-CORE-05 | 1.2.2 | Each employee shall have a manager; the system shall display the reporting hierarchy as an organization chart. | hr, all |
| FR-CORE-06 | 1.2.2 | The system shall show planned vs. actual headcount per department and list vacant positions. | hr, executive |
| FR-CORE-07 | 1.2.3 | Employees shall record check-in/check-out; the system shall calculate daily working hours and overtime beyond the standard working day. | employee |
| FR-CORE-08 | 1.2.3 | Employees shall submit leave requests; the manager shall approve or reject them; the leave balance shall be updated automatically, and requests exceeding the balance shall be rejected. | employee, manager |
| FR-CORE-09 | 1.2.3 | HR shall define leave types with annual entitlements and assign a work arrangement (on-site, remote, hybrid, flexible hours) to each employee. | hr |
| FR-CORE-10 | 1.2.4 | Payroll specialists shall define salary components for each employee: base salary, bonuses, deductions and benefits. | payroll |
| FR-CORE-11 | 1.2.4 | The system shall run monthly payroll, calculating gross-to-net pay using configurable tax and social security rates, including overtime and unpaid leave; an approved payroll shall be locked. | payroll |
| FR-CORE-12 | 1.2.4 | The system shall generate employee payslips and a monthly statutory report (total tax and social security), exportable as CSV. | payroll |
| FR-CORE-13 | 1.2.5 | Employees shall view their own profile, payslips, leave balance and documents, and update a limited set of personal fields (phone, address, IBAN). | employee |
| FR-CORE-14 | 1.2.5 | Employees shall submit general HR requests (e.g. employment certificate, document update) and track their status. | employee, hr |
| FR-CORE-15 | 1.2.5 | Managers shall view their team's information, attendance and pending requests, and act on them from a single page. | manager |


### 1.3 Module 2 – Talent Acquisition & Development

| ID | Feature | Requirement | Role |
|---|---|---|---|
| FR-TAL-01 | 2.2.1 | Managers shall open job requisitions for positions with open seats; HR shall approve or reject them; an approved requisition shall be published as a job posting that is internal, external or both. | manager, hr, recruiter |
| FR-TAL-02 | 2.2.1 | Candidates shall browse published external postings on a public careers page, apply with a CV file and a list of their skills, and track the status of their applications. | candidate |
| FR-TAL-03 | 2.2.1 | The system shall screen every application by calculating a match score between the applicant's skills and the competencies required by the position; recruiters shall sort and filter applications by this score. | recruiter |
| FR-TAL-04 | 2.2.1 | Recruiters shall move applications through the pipeline stages (applied, screening, interview, offer, hired, rejected); every stage change shall be recorded with its date and the user who made it. | recruiter |
| FR-TAL-05 | 2.2.1 | Recruiters shall schedule interviews and assign interviewers; each interviewer shall submit a scorecard with a rating (1–5) per criterion and a hire / no-hire recommendation. | recruiter, manager, employee |
| FR-TAL-06 | 2.2.1 | Recruiters shall make the hiring decision; hiring shall create the employee record in Core HR (position, manager, hire date) and close the requisition when all its seats are filled; applicants shall be notified of the decision. | recruiter |
| FR-TAL-07 | 2.2.2 | HR shall define onboarding and offboarding checklist templates whose tasks have a responsible party (HR, IT, manager or the employee) and a due date relative to the hire or termination date. | hr |
| FR-TAL-08 | 2.2.2 | When an employee is hired or terminated, the system shall automatically create an onboarding or offboarding checklist from the template, including IT tasks for granting or revoking system access, and notify the responsible people; they shall complete their tasks, and HR shall see the progress and overdue tasks of all checklists. | hr, manager, employee |
| FR-TAL-09 | 2.2.3 | HR shall open review cycles; employees and managers shall define weighted goals (OKRs with measurable key results, or KPIs with a target value) and update their progress during the cycle. | hr, manager, employee |
| FR-TAL-10 | 2.2.3 | In a review cycle, the employee shall submit a self-appraisal and the manager a manager appraisal with ratings from 1 to 5; the manager's final rating shall complete the review and be visible to the employee. | employee, manager |
| FR-TAL-11 | 2.2.3 | Employees shall request 360-degree feedback from colleagues, direct reports and their manager; the reviewee and the manager shall see only the aggregated results. | employee, manager |
| FR-TAL-12 | 2.2.3 | Managers and colleagues shall give continuous feedback (recognition or a development note) to an employee at any time, outside review cycles. | all internal |
| FR-TAL-13 | 2.2.4 | HR shall maintain a competency catalog with proficiency levels from 1 to 5 and define the required level of each competency per position; managers shall assess their direct reports' competency levels. | hr, manager |
| FR-TAL-14 | 2.2.4 | HR shall manage training programs (competencies developed, capacity, dates, certificate); employees shall enroll, managers shall approve enrollments, and a completed training with a certificate shall be added to the employee's qualifications in Core HR. | hr, employee, manager |
| FR-TAL-15 | 2.2.4 | The system shall show each employee's skill gaps against their current position and a chosen target position, and recommend training programs that close these gaps. | employee, manager |
| FR-TAL-16 | 2.2.5 | HR shall define career paths as sequences of positions; employees shall see their possible next positions with the skill gaps for each, and apply to internal postings through the same recruitment pipeline; an accepted internal application shall change the employee's position in Core HR. | hr, employee |
| FR-TAL-17 | 2.2.5 | Managers shall rate the potential of their direct reports; the system shall place employees on a 9-box grid (last performance rating × potential) and mark high-potential employees. | manager, hr |
| FR-TAL-18 | 2.2.5 | HR shall mark critical positions and nominate successors with a readiness level (ready now, 1–2 years, 3+ years); the system shall list critical positions without a ready successor. | hr, executive |

### 1.4 Module 3 – People Analytics & Workforce Intelligence

Features 3.2.1 (HR Analytics Dashboard), 3.2.2 (Workforce Planning & Forecasting), 3.2.3 (Employee Retention & Attrition Prediction), 3.2.4 (Skills & Talent Intelligence) and 3.2.5 (Scenario Analysis & Decision Support) are implemented. All figures are calculated from live data of the other modules and refer to complete months, except headcount and open requisitions, which are as of today. Forecasts start with the current month.

| ID | Feature | Requirement | Role |
|---|---|---|---|
| FR-ANL-01 | 3.2.1 | HR and executives shall see an HR dashboard for the whole company or one department (with its sub-departments); managers shall see it for their own organization (direct and indirect reports). Every indicator shall show its value, the change against the previous period and a monthly trend over a selectable period of 6, 12 or 24 months. | hr, executive, manager |
| FR-ANL-02 | 3.2.1 | The dashboard shall show headcount: active employees today, planned seats and the vacancy rate, the headcount at the end of every month, hires and exits per month, and the distribution by tenure, age and work arrangement. | hr, executive, manager |
| FR-ANL-03 | 3.2.1 | The dashboard shall show employee turnover: the rolling 12-month turnover rate (exits ÷ average headcount), the 12-month retention rate, the share of exits in the first year of employment and the reasons for leaving. | hr, executive, manager |
| FR-ANL-04 | 3.2.1 | The dashboard shall show absenteeism: the monthly absenteeism rate (days of absence leave such as sick leave, plus working days without a check-in or any leave, divided by the expected working days), and overtime and worked hours per employee from attendance. | hr, executive, manager |
| FR-ANL-05 | 3.2.1 | The dashboard shall show recruitment performance: open and pending requisitions and open seats, applications and hires per month, the hiring funnel by pipeline stage, average time to hire and time to fill, the share of internal hires and the match score of hired applicants. | hr, executive, manager |
| FR-ANL-06 | 3.2.1 | The dashboard shall show labor costs from approved payroll runs only: gross pay per month, cost per employee, the share of overtime pay and bonuses, and the cost per employee by department. | hr, executive |
| FR-ANL-07 | 3.2.1 | Executives and HR shall enter the company's monthly revenue; the dashboard shall show employee productivity as revenue per employee and the labor cost share of revenue, together with average worked hours, goal progress of the open review cycle and the distribution of the latest performance ratings. | executive, hr |
| FR-ANL-08 | 3.2.1 | The dashboard shall compare indicators with configurable targets, list the indicators and departments that miss their target together with critical positions without a ready successor, show a department table, and export its figures as CSV. | hr, executive, manager |
| FR-ANL-09 | 3.2.2 | HR and executives shall maintain workforce plans with business objectives for a horizon of 6, 12 or 24 months: revenue growth, change of revenue per employee, a yearly pay raise and its month, and optional headcount targets per department. Plans are drafts until an executive approves one; the approved plan replaces the previous one, is locked and can be copied. Changes are audited and HR is notified of an approval. | hr, executive |
| FR-ANL-10 | 3.2.2 | The system shall forecast the headcount without new hires (supply) for every month of the horizon, per department and for the company, from today's headcount, the attrition rate measured over the last 12 months, signed hires with a future start date and known leavers, with an 80 % range, and check the exit forecast against the last year. | hr, executive |
| FR-ANL-11 | 3.2.2 | The system shall forecast the headcount required by the business objectives (demand): the average headcount of the last 12 months grows with the revenue target and shrinks with the productivity target; a department target of the plan replaces it. Without an approved plan the historical trend of revenue and productivity is used. | hr, executive |
| FR-ANL-12 | 3.2.2 | The system shall derive a hiring plan per department and month: hires needed (growth and replacement), signed hires, open requisition seats, hires not covered yet, the needed against the past hiring pace, the planned seats of the positions, and the date by which recruiting must start given the measured lead time. | hr, executive |
| FR-ANL-13 | 3.2.2 | The system shall forecast workforce capacity: available full-time equivalents and working hours per month from the planned headcount and the availability of the same calendar month last year (leave, sick leave, unexcused days), and the overtime of the recent months in full-time equivalents per department. | hr, executive |
| FR-ANL-14 | 3.2.2 | The system shall forecast personnel costs per month with and without new hires from the pay per head of approved payroll runs, last year's bonuses of the calendar month and the planned raises, together with the revenue forecast and the labor cost share of revenue; it shall recommend actions (start recruiting, hiring pace, overtime, planned seats, rising cost share, changing attrition) and export the forecast as CSV. | hr, executive |
| FR-ANL-15 | 3.2.3 | HR shall train an attrition model on the history of the last 12 months: every person-month with the features known on its first day (tenure and first year, overtime and sick or unexcused days of the 3 months before, pay against the median of the same position, time since the last raise or job change, the latest performance rating, voluntary exits in the department in the last 6 months) and whether the person left voluntarily in that month. Dismissals, ended contracts and retirements are not predicted; age, gender, names and department are never features. | hr |
| FR-ANL-16 | 3.2.3 | The system shall measure every model by cross-validation grouped by person (AUC, share of exits among the riskiest 20 %, predicted against actual exits per fifth of risk), compare it with a baseline of department exit rates, backtest it on the last 3 months with a model that never saw them, and show what each factor does to the odds of leaving. | hr, executive |
| FR-ANL-17 | 3.2.3 | HR and executives shall see, for the company or a department, and managers for their own organization: expected voluntary exits and the predicted attrition rate against the last 12 months and the turnover target, the number of people at high risk and of high performers at high risk, the risk distribution, a department table with the main factor, and alerts (departments above target, high performers or holders and successors of critical positions at high risk, people at high risk without an action, a stale model); exportable as CSV without names. | hr, executive, manager |
| FR-ANL-18 | 3.2.3 | HR (everyone in the scope) and managers (their direct reports) shall see each person's probability of leaving voluntarily within 12 months, its level (low, medium, high), its change since the previous run, the factors that raise or lower it and suggested retention actions. | hr, manager |
| FR-ANL-19 | 3.2.3 | HR and the direct manager shall plan retention actions (stay interview, workload, wellbeing, compensation review, career plan, recognition, flexible working) with a due date and a note, and complete or cancel them with an outcome; HR is told about a manager's action and the manager about HR's; overdue actions are flagged. | hr, manager |
| FR-ANL-20 | 3.2.3 | A new model run shall replace the active one, keep the previous one for comparison, and notify each manager whose direct reports have newly reached a high risk; the overview shall show how many people left since the earlier run and how many of them the model had rated medium or high. | hr, manager |
| FR-ANL-21 | 3.2.4 | HR and executives shall see, for the company or a department, and managers for their own organization, how well the assessed competency levels cover the levels each role requires: average role readiness (share of the required levels held) against a target, people with skill gaps and the missing levels, a heatmap of coverage per department and competency, a competency table and a department table, and how many people are assessed and how current the assessments are. | hr, executive, manager |
| FR-ANL-22 | 3.2.4 | The system shall identify organizational skill gaps and risks: short competencies (coverage under a threshold), a thin bench (fewer than two experts), experts of scarce competencies with a high attrition risk (3.2.3) and gaps no open training develops; it shall rank development actions (fill a training by the gap levels it closes, create a program, mentoring by experts, internal moves, hiring for a target, updating assessments), show the levels and experts of each competency, and export the figures as CSV without names. | hr, executive, manager |
| FR-ANL-23 | 3.2.4 | The system shall match employees with roles: for open, requested and critical positions the number of people ready now and ready soon (bench strength), and for any position the internal people ranked by readiness with their gaps, latest rating, potential, career-path step, successor status and the trainings that close their gaps; moves to a lower grade are not proposed. | hr, executive, manager |
| FR-ANL-24 | 3.2.4 | HR and the direct manager shall see a person's opportunities: readiness and gaps in the current role, strengths, the best-fitting other roles, the open trainings that close the gaps of the current and the next role, and the short competencies the person could teach as a mentor. | hr, manager |
| FR-ANL-25 | 3.2.4 | HR and executives shall set strategic skill targets (competency, minimum level, people needed, due date, company or department); the system shall show the people at the level today, those in a training that reaches it, those one level away, what remains, and whether the target is met, on track, behind or overdue. Changes are audited. | hr, executive |
| FR-ANL-26 | 3.2.4 | HR and the direct manager shall suggest a matching role to an employee; the suggestion is recorded and audited, the employee is notified (with the internal job if one is open) and decides whether to apply, and the manager is told when HR suggested it. The same role is not suggested to the same person again within 90 days. | hr, manager |
| FR-ANL-27 | 3.2.5 | HR and executives shall prepare workforce scenarios on top of a workforce plan (the approved one by default) with a horizon of 6, 12 or 24 months, optional changes of the revenue growth and the yearly raise, and up to 20 changes: hires (a department or a role, people, month, pay), reductions (by not replacing leavers or by layoffs), hiring freezes, moves of people and their work to another department (restructuring, mergers), pay raises, pay adjustments toward the position's median, one-off bonuses, retention programmes (change of attrition and monthly cost) and trainings (competency, level, participants, cost). Drafts can be changed, copied and deleted; changes are validated and audited. | hr, executive |
| FR-ANL-28 | 3.2.5 | The system shall simulate a scenario month by month with the stock-flow model of the workforce forecast, so that a scenario without changes equals the forecast with the plan: headcount, the work each department needs, hires, exits, layoffs, labor cost, overtime and its pay, one-off costs (hiring, severance, bonuses, trainings, programmes) and the work left undone. A scenario can be simulated without saving it. | hr, executive |
| FR-ANL-29 | 3.2.5 | The system shall show the business impact of a scenario against the plan: the net impact (cost and revenue at risk together), the change of labor cost, one-off costs, revenue at risk (unfilled work and seats left empty after exits), expected exits, the labor cost share of revenue, overtime per person and, for trainings and hires, role readiness and skill coverage (3.2.4); per department, per month and for each change on its own, with the interaction of the changes. | hr, executive |
| FR-ANL-30 | 3.2.5 | The system shall support the decision: estimate how workload and pay change voluntary attrition with the active attrition model (3.2.3), test how the net impact moves with attrition, revenue growth, the cost of a hire, the revenue lost to unfilled work and the strength of these effects (sensitivity), and flag what needs attention (recruiting that must start now, layoffs and their alternative, departments with scarce experts, work left undone, overtime above target, rising attrition, more people than planned seats, a smaller raise than planned, the cost of an avoided exit). | hr, executive |
| FR-ANL-31 | 3.2.5 | HR and executives shall compare the plan and up to six scenarios side by side (headcount, total cost, revenue at risk, exits, overtime, cost share of revenue, readiness, net impact) with the best value of each measure marked, and export a scenario's impact as CSV. | hr, executive |
| FR-ANL-32 | 3.2.5 | HR or an executive shall submit a scenario for a decision, which locks it; an executive accepts it or rejects it with a reason. The executives are notified of a submission, HR and the author of the decision, and decisions are audited. An accepted scenario can become a draft workforce plan whose department targets are the headcounts the scenario reaches. | hr, executive |

### 1.5 Module 4 – AI-Powered HR Experience & Process Automation

Features 4.2.1 (AI HR Assistant, the *HR Copilot*), 4.2.2 (Intelligent Workflow Automation), 4.2.3 (AI-Powered HR Decision Support) and 4.2.4 (Employee Experience & Engagement) are implemented. The language model is only an assistant: it never reads the database, changes data or decides about a person. Every feature also works without it, with simpler answers. *All internal* means every role except `candidate`.

| ID | Feature | Requirement | Role |
|---|---|---|---|
| FR-AI-01 | 4.2.1 | The HR Copilot shall answer questions about company policies in natural language, only from the published policy documents and with the passages it used as sources. If no passage answers the question, it shall say so and refer to HR. | all internal |
| FR-AI-02 | 4.2.1 | HR shall write, upload (text, Markdown or PDF), change, deactivate and delete policy documents; changes apply to the next question. All internal users shall read the active policies. | hr, all internal |
| FR-AI-03 | 4.2.1 | The Copilot shall show users their own data from the live system: leave balances and requests, payslips, HR requests, recommended trainings and open internal jobs. | all internal |
| FR-AI-04 | 4.2.1 | The Copilot shall answer questions that belong to a role: the team today and pending leave requests for managers, headcount for HR and executives, the open workload for HR, and the payroll runs for payroll staff. | manager, hr, executive, payroll |
| FR-AI-05 | 4.2.1 | The Copilot shall prepare actions as a card that the user confirms or cancels: a leave request, an HR request, a decision on a leave request of the own team (with a reason) and ending an employment (HR only, with a reason and the typed name of the person). Nothing shall change before the confirmation. A card can be corrected in the chat, is valid for 10 minutes and once, and a user has at most one open card. | all internal, manager, hr |
| FR-AI-06 | 4.2.1 | Users shall see their own conversations, continue them and delete one or all of them; nobody else shall have access. Old conversations shall be deleted after a retention period. | all internal |
| FR-AI-07 | 4.2.1 | Without a language model, the Copilot shall still answer policy questions with the best passage, recognise common requests by rules, and tell the user that it works in basic mode. | all internal |
| FR-AI-08 | 4.2.2 | Workflows shall be described in definition files with a form and steps (approval, notification, action, condition, timer). Every file shall be validated when it is loaded; a file with mistakes is listed with its errors and cannot be started. HR shall view the definitions and check a new one before it is installed. | hr |
| FR-AI-09 | 4.2.2 | Workflows shall start with a validated form or by an event of another module, if their definition names it. | all internal |
| FR-AI-10 | 4.2.2 | Approvers (the requester's manager, a person named in the form, or a role) shall find their open decisions in an inbox and approve or reject them with a comment. Nobody shall decide on their own request; without a manager HR decides. Requesters shall follow and cancel their requests; only the people involved and HR see them. | all internal |
| FR-AI-11 | 4.2.2 | If a decision is not made in time, the system shall escalate it to the person or role named in the definition and notify them; timers shall continue a workflow on a date or after a period, also after a restart. | manager, hr, admin |
| FR-AI-12 | 4.2.2 | Every workflow shall show its history: each step with the person responsible, the decision, the comment and the times; every transition is audited. | all internal |
| FR-AI-13 | 4.2.2 | Employees shall upload a medical report (PDF, text or photo). The system shall read the first day, the last day and the issuing institution from it; the employee checks and corrects these fields before the workflow starts, and HR compares them with the document. | employee, hr |
| FR-AI-14 | 4.2.2 | The system shall ship three workflows: equipment and system access (manager, IT, HR), internal transfer (both managers and HR; the employee record changes on the agreed day) and sick leave from a medical report (creates the leave request). | all internal |
| FR-AI-15 | 4.2.3 | The system shall create a memo with ranked options for four questions: which applicant to consider next (recruitment), who could move into a position (internal mobility), which training or role develops a person (development) and how open roles and missing skills of a team can be covered (allocation). Options, scores and their order come from the existing modules. | hr, manager, recruiter |
| FR-AI-16 | 4.2.3 | Every memo shall explain in plain language the factors for and against its options. The explanation shall not change the options or their order and shall not contain numbers or people that are not in the memo. | hr, manager, recruiter |
| FR-AI-17 | 4.2.3 | A person shall decide on each memo: accept the first option, choose another one or reject it; a different choice or a rejection needs a reason. The decision is recorded and audited, changes no other data and links to the page where the action is carried out. | hr, manager, recruiter |
| FR-AI-18 | 4.2.3 | HR and executives shall see an oversight report without names: how many recommendations were accepted, decided differently, rejected or are open, per question, and how long decisions took. | hr, executive |
| FR-AI-19 | 4.2.4 | HR shall prepare surveys with statements (1–5), the recommendation question (eNPS) and free text, publish them to the company or a department until a date, and end them; invited people are notified. | hr |
| FR-AI-20 | 4.2.4 | Invited people shall answer an open survey once and anonymously. | all internal |
| FR-AI-21 | 4.2.4 | When a survey has ended, the system shall classify its free texts by sentiment and topic, show only the aggregated result and delete the texts. | hr |
| FR-AI-22 | 4.2.4 | HR shall run recognition programs with categories and a nomination period. Employees and managers nominate colleagues with a reason, HR selects the winners, who are notified, and all internal users see them on the recognition wall. Nobody nominates or selects themself. | hr, employee, manager, all internal |
| FR-AI-23 | 4.2.4 | HR and executives shall see an engagement dashboard for the company and its departments, managers for their own organization: the engagement score, eNPS, participation, sentiment, topics and recognition, with the trend over the surveys. | hr, executive, manager |
| FR-AI-24 | 4.2.4 | The system shall offer the engagement score per department and period to other modules through a service function, with the same protection of small groups. | — |

---

## 2. Non-Functional Requirements

Each non-functional requirement belongs to one of the quality attributes in [quality_attributes.md](quality_attributes.md) and defines a concrete, testable target for it.

| ID | Quality Attribute | Requirement |
|---|---|---|
| NFR-SEC-01 | Security | Passwords shall be stored only as bcrypt hashes. |
| NFR-SEC-02 | Security | Every API endpoint shall check the user's role; unauthorized requests shall be rejected with HTTP 403. |
| NFR-SEC-03 | Security | Session tokens shall expire after 60 minutes. |
| NFR-SEC-04 | Security | Session tokens shall be stored in `httpOnly` cookies so that client-side scripts cannot read them. |
| NFR-PRV-01 | Data Privacy | National ID, IBAN and salary fields shall be encrypted at rest. |
| NFR-PRV-02 | Data Privacy | Every view or change of sensitive personal data shall be written to the audit log. |
| NFR-PRV-03 | Data Privacy | Sensitive values shall be masked in the user interface unless the user's role requires the full value. |
| NFR-PRV-04 | Data Privacy | Employees shall access only their own records; managers shall access only the records of their direct reports. |
| NFR-PERF-01 | Performance | The employee list and search shall respond within 1 second for 5,000 employees (paginated). |
| NFR-PERF-02 | Performance | A monthly payroll run for 5,000 employees shall complete within 30 seconds. |
| NFR-REL-01 | Reliability | Payroll runs and approvals shall be atomic (all-or-nothing transactions). |
| NFR-REL-02 | Reliability | The system shall expose a health-check endpoint that reports the status of the application and the database. |
| NFR-MOD-01 | Modifiability | Business rules (standard working hours, default leave types and entitlements, tax and social security rates) shall be configurable without code changes, with sensible defaults (8-hour working day; Annual 14 days, Sick 10 days, Unpaid leave). |
| NFR-TST-01 | Testability | Every functional requirement shall be covered by at least one automated test that references its ID. |
| NFR-SEC-05 | Security | Public careers endpoints shall expose only published external postings; uploaded CVs shall be limited to PDF and Word files up to 5 MB and stored under random names. |
| NFR-PRV-05 | Data Privacy | Recruiters and interviewers shall not access salaries or other sensitive Core HR data; candidates shall access only their own applications. |
| NFR-PRV-06 | Data Privacy | 360-degree feedback results shall be shown only aggregated and only when at least 3 reviewers have answered; reviewer identities shall never be shown to the reviewee. |
| NFR-PRV-07 | Data Privacy | Personal data of rejected candidates shall be anonymized after a configurable retention period (default 12 months). |
| NFR-PERF-03 | Performance | The application list of a requisition shall respond within 1 second for 10,000 applications (paginated, sorted by match score). |
| NFR-REL-03 | Reliability | A hiring decision shall be atomic: the employee record, the application status, the requisition status and the onboarding checklist shall be saved together or not at all. |
| NFR-MOD-02 | Modifiability | Pipeline stages, scorecard criteria, the retention period and the high-potential threshold shall be configurable without code changes. |
| NFR-PRV-08 | Data Privacy | Analytics shall show only aggregated figures, never a value of one person. Absence, pay, overtime and performance figures of groups smaller than 5 employees (configurable) shall be hidden; labor costs and revenue shall be visible only to HR and executives. |
| NFR-PERF-04 | Performance | The HR dashboard shall respond within 2 seconds for 5,000 employees, for the whole company, a department, a manager's organization and a 24-month period. |
| NFR-MOD-03 | Modifiability | The dashboard targets, the minimum group size, the leave types that count as absence and the default trend length shall be configurable without code changes. |
| NFR-PERF-05 | Performance | The workforce forecast shall respond within 2 seconds for 5,000 employees, for the whole company, a department and a 24-month horizon. |
| NFR-MOD-04 | Modifiability | The history period, the default horizon, the width of the forecast range, the weight of the company attrition rate for small departments, the hiring pace warning and the payroll months behind the pay per head shall be configurable without code changes. |
| NFR-PRV-09 | Data Privacy | Individual attrition risks shall be shown only to HR and to the person's direct manager (without pay values), never to the person themself, other employees or executives; every view and export shall be audited; protected attributes (age, gender) shall never be model features; only the active and the previous model run shall keep personal scores; risks shall only prompt human decisions, never trigger an automatic action about a person. |
| NFR-REL-04 | Reliability | A model run shall be atomic: if it fails (e.g. too few exits to learn from), nothing is saved and the active model stays in use. |
| NFR-PERF-06 | Performance | A model run for 5,000 employees shall complete within 60 seconds; the attrition overview and the list of people at risk shall respond within 2 seconds. |
| NFR-MOD-05 | Modifiability | The training period, the risk horizon, the look-back of overtime and absence, the exit reasons that are not voluntary, the risk bands, the penalty, the number of folds and backtest months, the minimum number of exits, the age of a stale model and the high-performer rating shall be configurable without code changes. |
| NFR-PRV-10 | Data Privacy | Skills intelligence shall show names and individual levels only to HR (everyone in the scope) and to a person's direct manager (direct reports), never to executives or to the person through this view; an attrition risk level shall appear next to a name only for HR; groups under the minimum group size shall be hidden; viewing names and exporting shall be audited; age and gender shall never be used for matching; a match shall only prompt a human suggestion. |
| NFR-PERF-07 | Performance | The skills overview, the bench of all roles and the matches of a role shall respond within 2 seconds for 5,000 employees. |
| NFR-MOD-06 | Modifiability | The readiness bands (ready now, ready soon), the expert level, the minimum number of experts, the shortage threshold, the readiness target, the age of a stale assessment and the number of matches shown shall be configurable without code changes. |
| NFR-PRV-11 | Data Privacy | Scenario analysis shall be available only to HR and executives and show only aggregates: pay adjustments and attrition effects are calculated per person but reported as sums of groups, pay figures of departments and pay adjustments under the minimum group size are hidden, no name appears in results or exports, exports are audited, and a scenario never changes a person's record (an executive decides on the whole proposal). |
| NFR-PERF-08 | Performance | The impact of a scenario (with every change on its own and the sensitivity check) and the comparison of four scenarios shall respond within 3 seconds for 5,000 employees. |
| NFR-MOD-07 | Modifiability | The cost of a hire and of a layoff in months of pay, the default training cost, the share of a capacity difference that becomes overtime, the revenue lost to unfilled work, the maximum number of changes and the ranges of the sensitivity check shall be configurable without code changes. |
| NFR-SEC-06 | Security | The language model shall not decide what a user may do: only the tools of the user's roles are offered and executed, whose data is used comes from the signed-in user, and role, permission and preconditions are checked by code when an action is prepared and again when it is carried out, whatever the model was told. |
| NFR-SEC-07 | Security | Uploaded files shall be limited to the allowed types (checked by content) and size, stored under random names outside the web root and sent only as downloads. Workflow definitions shall contain no code and shall only use whitelisted actions, each carried out with the rights of a real user. |
| NFR-SEC-08 | Security | Secrets (the signing and encryption keys, the first administrator's password, the key of the language model provider) shall be read only from environment variables or the file `backend/.env`, which is not in version control; environment variables win. A provider key in `config.yaml` shall be refused, and error messages shall not contain values of the file. |
| NFR-PRV-12 | Data Privacy | Only the text a task needs shall be sent to a language model. Results of tools (balances, pay, personal data) shall never be sent; national IDs, IBANs, card numbers, phone numbers and e-mail addresses shall be replaced by labels in every message; from a medical report only dates, numbers of days and the institution shall be sent, never the diagnosis. |
| NFR-PRV-13 | Data Privacy | In decision support, people shall appear to the language model and in stored texts only as labels ("Person A"). Protected attributes (age, gender, marital status, nationality, religion, health) shall never be used or sent. Memos shall be visible only to HR, to recruiters for recruitment and to managers for their direct reports, never to a person who appears in them. |
| NFR-PRV-14 | Data Privacy | Survey answers shall be stored without a person and without a time. Results shall be shown only after the end of the survey and only for groups with at least 5 responses (configurable, minimum 3, fixed when the survey is published), and a hidden group shall not be calculable from the visible ones. |
| NFR-PRV-15 | Data Privacy | Conversations, proposed actions, workflow forms and comments, document fields and nomination reasons shall be encrypted at rest. Audit entries of language model calls and workflows shall contain metadata only, never content. Conversations, uploaded files and memos shall be deleted after configurable retention periods. |
| NFR-REL-05 | Reliability | A slow, failing or missing language model shall not break a feature: calls are limited in time and repeated, then a fallback model is used, then offline rules. Answers that do not fit the expected format shall count as failed. |
| NFR-REL-06 | Reliability | Every workflow step shall be one transaction and shall be carried out exactly once, also after a crash or with parallel requests; a step that cannot be carried out stops the workflow, and HR can continue it. |
| NFR-PERF-09 | Performance | The HR Copilot shall answer within 1 second for 5,000 employees, not counting the response time of the language model. |
| NFR-MOD-08 | Modifiability | The provider, the model of each task, the fallback model, time limits and retries shall be configurable without code changes, including a change to a server of the customer; prompts shall be versioned files. |
| NFR-MOD-09 | Modifiability | Workflows shall be added and changed in definition files without code changes; running workflows shall continue with the definition they were started with. |
| NFR-TST-02 | Testability | Automated tests and the demo data shall never call a real language model: a deterministic client takes its place. Models shall be compared by a separate evaluation script with fixed questions and expected results. |

*Non-functional requirements for Usability and Interoperability will be added later.*

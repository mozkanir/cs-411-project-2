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

*To be defined.*

### 1.5 Module 4 – AI-Powered HR Experience & Process Automation

*To be defined.*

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

*Non-functional requirements for Usability and Interoperability will be added later.*

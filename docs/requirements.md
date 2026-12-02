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

*To be defined.*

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

*Non-functional requirements for Usability and Interoperability will be added later.*

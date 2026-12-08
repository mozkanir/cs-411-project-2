# Quality Attributes

The system targets eight quality attributes. Security, data privacy, performance and reliability were explicitly requested by the customer; the remaining four follow from the stakeholder expectations and the product description.

The attributes are grouped into two categories:

- **External** attributes are observable by users and the customer while the system is running.
- **Internal** attributes concern the structure of the code and are visible mainly to the development team.

Measurable targets for each attribute are defined as non-functional requirements in [requirements.md](requirements.md).

| Category | Quality Attributes |
|---|---|
| External | Security, Data Privacy, Performance, Reliability, Usability, Interoperability |
| Internal | Modifiability, Testability |

---

## External Quality Attributes

### 1. Security

**Rationale:** The system stores highly sensitive data such as salaries, contracts and performance evaluations. It is used by eight different roles, and candidates access it from outside the company. Unauthorized access would harm both employees and the company.

**How we achieve it:**
- Authentication with password hashing (bcrypt) and token-based sessions (JWT) stored in `httpOnly` cookies that client-side scripts cannot read.
- Role-based access control (RBAC) checked on every endpoint, following the principle of least privilege (e.g. a recruiter cannot see salaries).
- Input validation on all requests and ORM-based database access to prevent injection attacks.
    
### 2. Data Privacy

**Rationale:** Personal data must be processed in compliance with data protection laws (KVKK / GDPR), which is a key expectation of the Data Protection Officer. Unlike security, which asks *who can access the system*, privacy asks *how personal data is handled* once it is accessed.

**How we achieve it:**
- Sensitive fields (national ID, IBAN, salary) are encrypted at rest in the database.
- Every access to personal data is recorded in an audit log.
- Analytics and machine learning features work on anonymized or aggregated data.
- Sensitive values are masked in the user interface (e.g. `TR** **** 1234`).
- Data of former employees and rejected candidates is anonymized after a retention period.

### 3. Performance

**Rationale:** The product targets medium-to-large enterprises with thousands of employees. Dashboards query large amounts of data, and payroll is calculated in bulk for the whole company.

**How we achieve it:**
- Database indexes on frequently queried fields and pagination for all lists.
- Dashboard metrics are calculated with aggregate database queries and a few bulk service calls per request, instead of one query per employee (AD-15).
- Heavy operations (payroll runs, model training) do not block user requests.
- Response times are measured with load tests on a generated dataset.

### 4. Reliability

**Rationale:** Errors in payroll or leave data directly affect employees' pay and rights. As the single source of truth for employee information, the system must keep its data consistent and stay available.

**How we achieve it:**
- Database transactions for critical operations (payroll runs, approvals), so that no operation is left half-completed.
- Consistent validation and error handling across all modules.
- A health-check endpoint and a database backup script.
- Graceful degradation: if an AI component fails, the rest of the system keeps working (e.g. the HR Copilot switches to a fallback model and then to offline rules).

### 5. Usability

**Rationale:** Most users (employees, managers, candidates) are not technical.

**How we achieve it:**
- A single dashboard that adapts its content to the user's role.
- The HR Copilot, which lets users ask questions in natural language.
- Clear error, confirmation and status messages.

### 6. Interoperability

**Rationale:** The product is described as having an API-first architecture. Customers need to connect the HRM system to their existing tools, such as ERP and accounting software.

**How we achieve it:**
- Every feature is exposed through a REST API. Our own web front end is just another client of this API, so anything a user can do in the UI, an external system can also do.
- Automatically generated OpenAPI (Swagger) documentation.
- Data export in CSV and JSON formats.

---

## Internal Quality Attributes

### 7. Modifiability

**Rationale:** HR rules change often because of new legislation, tax rates and company policies. In addition, the four modules are developed in parallel by four team members.

**How we achieve it:**
- A modular monolith with a layered structure inside each module.
- Modules communicate only through each other's service interfaces, never through internal code.
- An event bus keeps modules loosely coupled.
- Business rules such as tax rates are stored in configuration instead of code.

### 8. Testability

**Rationale:** The software must be tested against its requirements, and calculations such as payroll must be verifiable.

**How we achieve it:**
- Business logic lives in the service layer and can be tested independently of the HTTP layer.
- Because the front end uses the same REST API, API tests verify the same behavior that users trigger through the UI.
- Automated tests with pytest using an in-memory SQLite database.
- Each test refers to the requirement ID it verifies.

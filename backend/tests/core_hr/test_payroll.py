"""Payroll: salary components, monthly runs, payslips and the statutory report
(FR-CORE-10, FR-CORE-11, FR-CORE-12, NFR-REL-01, NFR-PRV-01, NFR-PRV-02)."""

import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text

from app.core_hr.calendar import month_range, working_days
from app.core_hr.leave.models import LeaveRequest, LeaveType
from app.core_hr.payroll import service as payroll_service
from app.core_hr.payroll.calculator import PayInput, Rates, SalaryPeriod, calculate
from app.core_hr.payroll.models import PayrollRun, Payslip

PAYROLL_EMAIL = "pay@hrm.local"
RATES = Rates(income_tax=Decimal("0.15"), social_security=Decimal("0.14"),
              overtime_multiplier=Decimal("1.5"), standard_hours_per_day=Decimal("8"))

# The last complete month: a run for it is always allowed.
LAST = date.today().replace(day=1) - timedelta(days=1)
FIRST, END = month_range(LAST.year, LAST.month)
DAYS = working_days(FIRST, END)
WORKDAY = next(FIRST + timedelta(days=i) for i in range(7) if (FIRST + timedelta(days=i)).weekday() < 5)


# ---------- Calculator (pure function) ----------

def test_fr_core_11_full_month_without_extras():
    pay = calculate(PayInput(working_days=20, periods=[SalaryPeriod(Decimal("20000"), 20)]), RATES)
    assert (pay.base_pay, pay.gross, pay.income_tax, pay.social_security, pay.net) == (
        Decimal("20000.00"), Decimal("20000.00"), Decimal("3000.00"), Decimal("2800.00"), Decimal("14200.00"))


def test_fr_core_11_overtime_bonus_benefit_unpaid_leave_and_deductions():
    pay = calculate(PayInput(
        working_days=20, periods=[SalaryPeriod(Decimal("16000"), 20)], overtime_hours=Decimal("4"),
        unpaid_leave_days=2, bonuses=[("Q bonus", Decimal("1000"))], benefits=[("Meal", Decimal("500"))],
        deductions=[("Loan", Decimal("300"))]), RATES)
    # daily 800, hourly 100: overtime 4 × 100 × 1.5 = 600, unpaid 2 × 800 = 1600
    assert (pay.overtime_pay, pay.unpaid_leave_deduction) == (Decimal("600.00"), Decimal("1600.00"))
    assert pay.gross == Decimal("16500.00")  # 16000 + 600 + 1000 + 500 − 1600
    assert pay.net == pay.gross - pay.income_tax - pay.social_security - Decimal("300")


def test_fr_core_11_mid_month_salary_change_is_prorated():
    pay = calculate(PayInput(working_days=20, periods=[SalaryPeriod(Decimal("10000"), 10),
                                                       SalaryPeriod(Decimal("20000"), 10)]), RATES)
    assert pay.base_pay == Decimal("15000.00") and pay.monthly_salary == Decimal("20000.00")


# ---------- API fixtures ----------

@pytest.fixture
def staff(client, team, make_user, login):
    """Dev and lead have contracts; the other employee and HR have none."""
    start = str(date.today() - timedelta(days=400))
    for person, salary in ((team.dev, "22000"), (team.lead, "30000")):
        assert client.post(f"/api/employees/{person.id}/contracts",
                           json={"contract_type": "permanent", "start_date": start, "salary": salary}).status_code == 201
    make_user(PAYROLL_EMAIL, "payroll")
    login(PAYROLL_EMAIL)
    return team


def create_run(client, year=LAST.year, month=LAST.month):
    return client.post("/api/payroll/runs", json={"year": year, "month": month})


def payslip_of(client, run_id, employee_id):
    items = client.get(f"/api/payroll/runs/{run_id}/payslips").json()["items"]
    summary = next(p for p in items if p["employee_id"] == employee_id)
    return client.get(f"/api/payroll/payslips/{summary['id']}").json()


# ---------- FR-CORE-10: salary components ----------

def test_fr_core_10_payroll_manages_salary_components(client, staff):
    body = {"employee_id": staff.dev.id, "kind": "benefit", "name": "Meal card", "amount": "750"}
    created = client.post("/api/payroll/components", json=body)
    assert created.status_code == 201 and created.json()["recurring"] is True

    one_time = {**body, "kind": "bonus", "name": "Launch bonus", "recurring": False}
    assert client.post("/api/payroll/components", json=one_time).status_code == 422  # needs year and month
    assert client.post("/api/payroll/components",
                       json={**one_time, "year": LAST.year, "month": LAST.month}).status_code == 201

    listed = client.get("/api/payroll/components", params={"employee_id": staff.dev.id}).json()
    assert {c["name"] for c in listed} == {"Meal card", "Launch bonus"}
    assert client.delete(f"/api/payroll/components/{created.json()['id']}").status_code == 204
    assert len(client.get("/api/payroll/components", params={"employee_id": staff.dev.id}).json()) == 1


def test_fr_core_10_only_payroll_manages_components(client, staff, login):
    login(staff.hr.email, staff.hr.password)
    assert client.get("/api/payroll/components", params={"employee_id": staff.dev.id}).status_code == 403
    assert client.post("/api/payroll/runs", json={"year": LAST.year, "month": LAST.month}).status_code == 403


# ---------- FR-CORE-11: runs ----------

def test_fr_core_11_run_calculates_payslips_for_employees_with_contracts(client, staff):
    run = create_run(client)
    assert run.status_code == 201, run.text
    run = run.json()
    assert run["status"] == "draft" and run["employee_count"] == 2
    assert any("no contract" in w for w in run["warnings"])  # the others are reported, not paid

    dev = payslip_of(client, run["id"], staff.dev.id)
    assert dev["base_pay"] == "22000.00" and dev["working_days"] == DAYS
    lead = payslip_of(client, run["id"], staff.lead.id)
    assert Decimal(run["total_net"]) == Decimal(dev["net"]) + Decimal(lead["net"])


def test_fr_core_11_run_uses_overtime_unpaid_leave_and_components(client, staff, db, login):
    login(staff.hr.email, staff.hr.password)  # HR records 2 hours of overtime
    at = lambda h: datetime(WORKDAY.year, WORKDAY.month, WORKDAY.day, h, tzinfo=timezone.utc).isoformat()  # noqa: E731
    client.put(f"/api/attendance/employees/{staff.dev.id}/{WORKDAY}",
               json={"check_in": at(8), "check_out": at(18), "note": "Release"})
    unpaid_type = db.scalar(select(LeaveType).where(LeaveType.code == "UNPAID"))
    db.add(LeaveRequest(employee_id=staff.dev.id, leave_type_id=unpaid_type.id, start_date=WORKDAY,
                        end_date=WORKDAY, days=1, status="approved"))
    db.commit()

    login(PAYROLL_EMAIL)
    client.post("/api/payroll/components", json={"employee_id": staff.dev.id, "kind": "bonus", "name": "Bonus",
                                                 "amount": "1000", "recurring": False,
                                                 "year": LAST.year, "month": LAST.month})
    dev = payslip_of(client, create_run(client).json()["id"], staff.dev.id)

    daily = Decimal("22000") / DAYS
    assert Decimal(dev["overtime_hours"]) == 2 and dev["unpaid_leave_days"] == 1
    assert dev["overtime_pay"] == str((daily / 8 * 2 * Decimal("1.5")).quantize(Decimal("0.01")))
    assert dev["unpaid_leave_deduction"] == str(daily.quantize(Decimal("0.01")))
    assert dev["bonuses"] == "1000.00" and dev["lines"][0]["name"] == "Bonus"


def test_fr_core_11_one_run_per_month_and_not_in_the_future(client, staff):
    assert create_run(client).status_code == 201
    assert create_run(client).status_code == 409
    next_month = (date.today().replace(day=28) + timedelta(days=10))
    assert create_run(client, next_month.year, next_month.month).status_code == 422


def test_fr_core_11_draft_is_recalculated_and_approved_run_is_locked(client, staff, login):
    run_id = create_run(client).json()["id"]
    login(staff.hr.email, staff.hr.password)
    client.post(f"/api/employees/{staff.other.id}/contracts",
                json={"contract_type": "permanent", "start_date": str(FIRST), "salary": "18000"})

    login(PAYROLL_EMAIL)
    assert client.post(f"/api/payroll/runs/{run_id}/recalculate").json()["employee_count"] == 3
    approved = client.post(f"/api/payroll/runs/{run_id}/approve").json()
    assert approved["status"] == "approved" and approved["approved_by_name"]

    assert client.post(f"/api/payroll/runs/{run_id}/recalculate").status_code == 409
    assert client.post(f"/api/payroll/runs/{run_id}/approve").status_code == 409
    assert client.delete(f"/api/payroll/runs/{run_id}").status_code == 409


def test_fr_core_11_draft_run_can_be_deleted(client, staff, db):
    run_id = create_run(client).json()["id"]
    assert client.delete(f"/api/payroll/runs/{run_id}").status_code == 204
    assert db.scalar(select(func.count()).select_from(Payslip)) == 0
    assert create_run(client).status_code == 201  # the month is free again


def test_nfr_rel_01_failed_run_leaves_nothing_behind(client, staff, db, monkeypatch):
    class BrokenAudit:
        @staticmethod
        def record(*args, **kwargs):
            raise RuntimeError("disk full")

    monkeypatch.setattr(payroll_service, "audit", BrokenAudit)  # fails after the payslips are calculated
    with pytest.raises(RuntimeError):
        create_run(client)
    assert db.scalar(select(func.count()).select_from(PayrollRun)) == 0
    assert db.scalar(select(func.count()).select_from(Payslip)) == 0


# ---------- FR-CORE-12: payslips and statutory report ----------

def test_fr_core_12_employee_sees_own_payslip_only_after_approval(client, staff, login):
    run_id = create_run(client).json()["id"]
    dev_slip = payslip_of(client, run_id, staff.dev.id)["id"]
    lead_slip = payslip_of(client, run_id, staff.lead.id)["id"]

    login(staff.dev.email, staff.dev.password)
    assert client.get("/api/payroll/payslips/me").json() == []
    assert client.get(f"/api/payroll/payslips/{dev_slip}").status_code == 404  # still a draft

    login(PAYROLL_EMAIL)
    client.post(f"/api/payroll/runs/{run_id}/approve")

    login(staff.dev.email, staff.dev.password)
    assert [p["id"] for p in client.get("/api/payroll/payslips/me").json()] == [dev_slip]
    assert client.get(f"/api/payroll/payslips/{dev_slip}").json()["net"]
    assert client.get(f"/api/payroll/payslips/{lead_slip}").status_code == 403  # not even the manager's
    notes = client.get("/api/notifications").json()["items"]
    assert any(n["link"] == f"/payslip.html?id={dev_slip}" for n in notes)

    login(staff.lead.email, staff.lead.password)  # a manager cannot read their report's payslip
    assert client.get(f"/api/payroll/payslips/{dev_slip}").status_code == 403


def test_nfr_prv_02_payroll_views_are_audited(client, staff, as_admin, login):
    login(PAYROLL_EMAIL)
    run_id = create_run(client).json()["id"]
    payslip_of(client, run_id, staff.dev.id)
    client.get(f"/api/payroll/runs/{run_id}/statutory.csv")

    login("admin@hrm.local", "admin12345")
    actions = {e["action"] for e in client.get("/api/audit", params={"size": 100}).json()["items"]}
    assert {"payroll.run_created", "payroll.run_viewed", "payslip.viewed", "payroll.statutory_exported"} <= actions


def test_fr_core_12_statutory_report_totals(client, staff):
    run = create_run(client).json()
    response = client.get(f"/api/payroll/runs/{run['id']}/statutory.csv")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert f"statutory-report-{LAST.year}-{LAST.month:02d}.csv" in response.headers["content-disposition"]

    rows = list(csv.reader(io.StringIO(response.text)))
    people, total = rows[2:-1], rows[-1]
    assert len(people) == 2 and total[0] == "TOTAL"
    assert Decimal(total[3]) == sum(Decimal(r[3]) for r in people) == Decimal(run["total_income_tax"])
    assert Decimal(total[4]) == sum(Decimal(r[4]) for r in people)


def test_nfr_prv_01_pay_amounts_are_encrypted_at_rest(client, staff, db):
    client.post("/api/payroll/components", json={"employee_id": staff.dev.id, "kind": "benefit",
                                                 "name": "Meal card", "amount": "750"})
    create_run(client)
    net, base = db.execute(text("SELECT net, base_pay FROM payslips")).first()
    amount = db.execute(text("SELECT amount FROM salary_components")).scalar_one()
    assert "22000" not in base and "." not in net and "750" not in amount

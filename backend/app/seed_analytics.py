"""Demo data for Module 3 – People Analytics & Workforce Intelligence.

Called by ``app/seed.py`` after the Core HR and talent data exist. Like the other seed
scripts it writes the tables directly.

What it creates: monthly revenue for the two years before last month, so the dashboard can
show revenue per employee and the labor cost share of revenue (FR-ANL-07). Revenue per
employee grows about 0.6 % a month and is strongest in the fourth quarter. Last month is
left empty on purpose: in the demo an executive enters it and the dashboard updates.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.business.models import BusinessFigure
from app.analytics.dashboard.kpis import Timeline, bounds, last_months
from app.core_hr.employees.models import Employee

REVENUE_PER_EMPLOYEE = 205_000  # a month, two years ago
GROWTH = 1.006
SEASON = {1: 0.92, 2: 0.95, 3: 1.02, 4: 0.98, 5: 1.0, 6: 1.04, 7: 0.94, 8: 0.93, 9: 1.03, 10: 1.05, 11: 1.08,
          12: 1.15}


def populate(db: Session, rng, today: date, months: int = 24) -> dict:
    timeline = Timeline(db.scalars(select(Employee)))
    history = last_months(today, months)[:-1]  # last month stays empty for the demo
    for i, (year, month) in enumerate(history):
        first, last = bounds((year, month))
        average = (timeline.headcount(first - timedelta(days=1)) + timeline.headcount(last)) / 2
        per_employee = REVENUE_PER_EMPLOYEE * GROWTH ** i * SEASON[month] * rng.uniform(0.97, 1.03)
        db.add(BusinessFigure(year=year, month=month, revenue=Decimal(round(average * per_employee, -3)),
                              note="Imported from the finance system", updated_by_name="Finance import"))
    db.commit()
    return {"business_figures": len(history)}

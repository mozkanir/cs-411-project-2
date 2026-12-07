"""Business figures: the company's monthly results, entered by executives or HR (FR-ANL-07).

These are the only data analytics owns. Everything else on the dashboard is read live
from the owning modules (AD-15).
"""

from decimal import Decimal

from sqlalchemy import Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class BusinessFigure(Base):
    __tablename__ = "business_figures"
    __table_args__ = (UniqueConstraint("year", "month"),)

    year: Mapped[int]
    month: Mapped[int]
    revenue: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    note: Mapped[str | None] = mapped_column(String(200))
    updated_by_name: Mapped[str | None] = mapped_column(String(200))

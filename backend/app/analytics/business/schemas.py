from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FigureIn(BaseModel):
    revenue: Decimal = Field(ge=0, max_digits=16, decimal_places=2, description="Revenue of the month")
    note: str | None = Field(default=None, max_length=200)

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value


class FigureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    year: int
    month: int
    revenue: Decimal
    note: str | None
    updated_by_name: str | None
    updated_at: datetime

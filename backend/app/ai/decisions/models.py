"""Recommendations and what people decided about them (FR-AI-15, FR-AI-17).

No names are stored: people are kept as references and appear in texts as "Person A" (NFR-PRV-13). Their names are
looked up when a memo is shown, so an applicant whose data was removed (NFR-PRV-07) has no name here either.
Attrition risk is not stored at all (NFR-PRV-09).
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.platform.privacy import EncryptedString


class ContextType(StrEnum):
    RECRUITMENT = "recruitment"  # a job posting: which applicant next?
    MOBILITY = "mobility"        # a position: who inside the company fits?
    DEVELOPMENT = "development"  # a person: which training or next role?
    ALLOCATION = "allocation"    # a team: who could fill open roles, which skills are missing?


class RecommendationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"      # the first option
    OVERRIDDEN = "overridden"  # another option, or something that is not in the memo
    REJECTED = "rejected"      # nothing is done


class Recommendation(Base):
    __tablename__ = "ai_recommendations"
    # An id is never used again: a page that still shows a replaced memo must not decide on the new one, and the audit
    # entries of the two stay apart. SQLite would otherwise reuse the highest id after a delete.
    __table_args__ = {"sqlite_autoincrement": True}

    context: Mapped[str] = mapped_column(String(20), index=True)
    subject_id: Mapped[int | None]  # posting, position, employee or department; None: the manager's own team
    subject_title: Mapped[str | None] = mapped_column(String(200))  # None when the subject is a person
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), index=True)  # … then this is the person
    facts: Mapped[str] = mapped_column(EncryptedString)        # about the subject, as JSON
    ranking: Mapped[str] = mapped_column(String(300))          # what the order of the options is based on
    explanation: Mapped[str] = mapped_column(EncryptedString)  # as JSON, with pseudonyms
    offline: Mapped[bool]                                      # written by the template, not by a language model
    status: Mapped[str] = mapped_column(String(20), default=RecommendationStatus.PENDING, index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_by_name: Mapped[str] = mapped_column(String(200))
    chosen_rank: Mapped[int | None]
    reason: Mapped[str | None] = mapped_column(EncryptedString)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by_name: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None]

    options: Mapped[list["RecommendationOption"]] = relationship(
        order_by="RecommendationOption.rank", cascade="all, delete-orphan", lazy="selectin")


class RecommendationOption(Base):
    __tablename__ = "ai_recommendation_options"

    recommendation_id: Mapped[int] = mapped_column(ForeignKey("ai_recommendations.id"), index=True)
    rank: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    ref_id: Mapped[int | None]  # application, position, training or competency, depending on the kind
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))  # with a pseudonym when it is about a person
    factors: Mapped[str] = mapped_column(EncryptedString)  # as JSON

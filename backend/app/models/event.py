"""Event SQLAlchemy model (`events`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4A, 5, 8.9, and 9.1.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import CheckConstraint, Date, ForeignKey, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.event_participant import EventParticipant
    from app.models.employee_advance import EmployeeAdvance
    from app.models.expense_claim import ExpenseClaim
    from app.models.user import User


class EventStatus(str, Enum):
    """Allowed lifecycle statuses for `events.status`."""

    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


_VALID_EVENT_STATUSES_SQL = ", ".join(f"'{status.value}'" for status in EventStatus)


class Event(UpdatedAtMixin, Base):
    """Company event, trip, offsite, or project grouping claims and advances.

    Database-enforced invariants:
    - Unique `event_code` (`uq_events_event_code`).
    - Date range constraint `end_date >= start_date` (`ck_events_end_date_gte_start_date`).
    - Allowed `status` values enforced via `CHECK` (`ck_events_status_valid`).
    - `owner_id` FK uses `ON DELETE RESTRICT`.

    Note: `docs/DATABASE_DESIGN.md` does not specify a DB default for `status`,
    so callers must supply a valid `EventStatus` explicitly.
    """

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "end_date >= start_date",
            name="end_date_gte_start_date",
        ),
        CheckConstraint(
            f"status IN ({_VALID_EVENT_STATUSES_SQL})",
            name="status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    event_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False)

    # Relationships
    owner: Mapped[User] = relationship(
        "User",
        back_populates="owned_events",
    )
    participants: Mapped[list[EventParticipant]] = relationship(
        "EventParticipant",
        back_populates="event",
        passive_deletes=True,
    )
    expense_claims: Mapped[list[ExpenseClaim]] = relationship(
        "ExpenseClaim",
        back_populates="event",
    )
    employee_advances: Mapped[list[EmployeeAdvance]] = relationship(
        "EmployeeAdvance",
        back_populates="event",
    )

    def __repr__(self) -> str:
        return f"<Event id={self.id} event_code={self.event_code!r} status={self.status!r}>"

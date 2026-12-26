"""EventParticipant SQLAlchemy model (`event_participants`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4A, 5, and 9.1.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING
import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.event import Event
    from app.models.user import User


class ParticipantRole(str, Enum):
    """Allowed event participation roles per Section 4A of DATABASE_DESIGN.md.

    Note: Section 8.9 (Supporting Value Sets) omits `event_participants.participant_role`;
    values here follow Section 4A directly.
    """

    ORGANIZER = "ORGANIZER"
    ATTENDEE = "ATTENDEE"
    COORDINATOR = "COORDINATOR"


_VALID_PARTICIPANT_ROLES_SQL = ", ".join(
    f"'{role.value}'" for role in ParticipantRole
)


class EventParticipant(Base):
    """Junction entity associating users with events/trips/projects and their role.

    Database-enforced invariants:
    - Composite primary key `(event_id, user_id)` prevents duplicate membership.
    - `event_id` FK uses `ON DELETE CASCADE`; `user_id` FK uses `ON DELETE RESTRICT`.
    - Allowed `participant_role` values enforced via `CHECK`.

    Note: Per docs/DATABASE_DESIGN.md, `event_participants` does not include `updated_at`.
    """

    __tablename__ = "event_participants"
    __table_args__ = (
        CheckConstraint(
            f"participant_role IN ({_VALID_PARTICIPANT_ROLES_SQL})",
            name="participant_role_valid",
        ),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("events.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        primary_key=True,
        nullable=False,
    )
    participant_role: Mapped[str] = mapped_column(String(50), nullable=False)

    # Relationships
    event: Mapped[Event] = relationship(
        "Event",
        back_populates="participants",
    )
    user: Mapped[User] = relationship(
        "User",
        back_populates="event_participations",
    )

    def __repr__(self) -> str:
        return (
            f"<EventParticipant event_id={self.event_id} user_id={self.user_id} "
            f"role={self.participant_role!r}>"
        )

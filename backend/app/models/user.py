"""User SQLAlchemy model (`users`).

Source of truth: docs/DATABASE_DESIGN.md Sections 4A, 5, 8.9, 9.1, and 10.
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import UpdatedAtMixin

if TYPE_CHECKING:
    from app.models.department import Department
    from app.models.event import Event
    from app.models.event_participant import EventParticipant
    from app.models.approval import Approval
    from app.models.approval_history import ApprovalHistory
    from app.models.audit_log import AuditLog
    from app.models.employee_advance import EmployeeAdvance
    from app.models.expense_claim import ExpenseClaim
    from app.models.reimbursement import Reimbursement
    from app.models.user_identity import UserIdentity


class UserRole(str, Enum):
    """Allowed application roles for `users.role`."""

    EMPLOYEE = "EMPLOYEE"
    MANAGER = "MANAGER"
    FINANCE = "FINANCE"
    ADMIN = "ADMIN"


_VALID_ROLES_SQL = ", ".join(f"'{role.value}'" for role in UserRole)


class User(UpdatedAtMixin, Base):
    """Employee, manager, finance reviewer, or administrator account.

    Database-enforced invariants:
    - Unique `employee_code` (`uq_users_employee_code`).
    - Case-insensitive unique `email` (`uq_users_email_lower` on `LOWER(email)`).
    - Direct self-management blocked (`ck_users_no_self_manager`).
    - Allowed `role` values enforced via `CHECK` (`ck_users_role_valid`).
    - `department_id` FK uses `ON DELETE RESTRICT`; `manager_id` uses `ON DELETE SET NULL`.

    Service-layer invariants (NOT enforceable with a PostgreSQL CHECK constraint):
    - Multi-hop manager hierarchy cycles (e.g., A -> B -> A) must be rejected in Python services.
    - Local password credentials are optional to preserve existing provisioned users.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            f"role IN ({_VALID_ROLES_SQL})",
            name="role_valid",
        ),
        CheckConstraint(
            "manager_id IS NULL OR manager_id <> id",
            name="no_self_manager",
        ),
        Index(
            "uq_users_email_lower",
            func.lower(text("email")),
            unique=True,
        ),
        Index(
            "ix_users_manager_id_not_null",
            "manager_id",
            postgresql_where=text("manager_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    employee_code: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("departments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    manager_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )

    # Relationships
    department: Mapped[Department] = relationship(
        "Department",
        back_populates="users",
    )
    manager: Mapped[Optional[User]] = relationship(
        "User",
        remote_side=[id],
        back_populates="direct_reports",
        foreign_keys=[manager_id],
    )
    direct_reports: Mapped[list[User]] = relationship(
        "User",
        back_populates="manager",
        foreign_keys=[manager_id],
    )
    owned_events: Mapped[list[Event]] = relationship(
        "Event",
        back_populates="owner",
    )
    event_participations: Mapped[list[EventParticipant]] = relationship(
        "EventParticipant",
        back_populates="user",
    )
    expense_claims: Mapped[list[ExpenseClaim]] = relationship(
        "ExpenseClaim",
        back_populates="employee",
    )
    approvals: Mapped[list[Approval]] = relationship(
        "Approval",
        back_populates="approver",
    )
    approval_history: Mapped[list[ApprovalHistory]] = relationship(
        "ApprovalHistory",
        back_populates="changed_by_user",
    )
    employee_advances: Mapped[list[EmployeeAdvance]] = relationship(
        "EmployeeAdvance",
        back_populates="employee",
    )
    reimbursements: Mapped[list[Reimbursement]] = relationship(
        "Reimbursement",
        back_populates="employee",
    )
    audit_logs: Mapped[list[AuditLog]] = relationship(
        "AuditLog",
        back_populates="actor",
    )
    identities: Mapped[list[UserIdentity]] = relationship(
        "UserIdentity",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} employee_code={self.employee_code!r} role={self.role!r}>"

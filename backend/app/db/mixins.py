"""Reusable column mixins aligned with docs/DATABASE_DESIGN.md.

No concrete database tables or ORM models are defined here.
"""

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column


class UpdatedAtMixin:
    """Adds a UTC `updated_at` TIMESTAMPTZ column defaulting to `NOW()`.

    Follows DATABASE_DESIGN.md Section 2: never use `NOW() AT TIME ZONE 'utc'`
    on TIMESTAMPTZ columns.
    """

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

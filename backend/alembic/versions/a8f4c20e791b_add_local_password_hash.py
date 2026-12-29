"""add nullable local password hash to users

Revision ID: a8f4c20e791b
Revises: 309e129d35aa
Create Date: 2026-12-27

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a8f4c20e791b"
down_revision: Union[str, None] = "309e129d35aa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_hash", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "password_hash")

"""add user identities

Revision ID: 309e129d35aa
Revises: de8e120f5857
Create Date: 2026-12-27 18:00:34.856575

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '309e129d35aa'
down_revision: Union[str, None] = 'de8e120f5857'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_identities",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "issuer ~ '[^[:space:]]'",
            name=op.f("ck_user_identities_issuer_not_blank"),
        ),
        sa.CheckConstraint(
            "subject ~ '[^[:space:]]'",
            name=op.f("ck_user_identities_subject_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_identities_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_user_identities"),
        ),
        sa.UniqueConstraint(
            "issuer",
            "subject",
            name="uq_user_identities_issuer_subject",
        ),
        sa.UniqueConstraint(
            "user_id",
            "issuer",
            name="uq_user_identities_user_id_issuer",
        ),
    )


def downgrade() -> None:
    op.drop_table("user_identities")

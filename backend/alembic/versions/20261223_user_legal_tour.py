"""add legal acceptance timestamps/versions and tour_completed on users

Revision ID: 20261223_user_legal_tour
Revises: 20261215_user_tokens_valid_after
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261223_user_legal_tour"
down_revision: str | None = "20261215_user_tokens_valid_after"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("terms_accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("terms_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("responsibility_accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("responsibility_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "tour_completed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "tour_completed")
    op.drop_column("users", "responsibility_version")
    op.drop_column("users", "responsibility_accepted_at")
    op.drop_column("users", "terms_version")
    op.drop_column("users", "terms_accepted_at")

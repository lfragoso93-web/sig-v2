"""add durable tokens_valid_after cutoff column on users

Revision ID: 20261215_user_tokens_valid_after
Revises: 20261114_perf_query_indexes
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261215_user_tokens_valid_after"
down_revision: str | None = "20261114_perf_query_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("tokens_valid_after", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "tokens_valid_after")

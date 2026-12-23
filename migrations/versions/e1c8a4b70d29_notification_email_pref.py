"""email preference for notification copies

Revision ID: e1c8a4b70d29
Revises: d5f0a2c81e63
Create Date: 2026-12-23

Adds email_enabled to notification_prefs. Skipped if the column already exists.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e1c8a4b70d29"
down_revision: Union[str, None] = "d5f0a2c81e63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def upgrade() -> None:
    if "email_enabled" not in _columns("notification_prefs"):
        op.add_column(
            "notification_prefs",
            sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    if "email_enabled" in _columns("notification_prefs"):
        op.drop_column("notification_prefs", "email_enabled")

"""account deletion grace period

Revision ID: f2a7c9d4b816
Revises: e8b3f1c7a915
Create Date: 2026-12-13

Two nullable columns on users: when a deletion was asked for, and the date it becomes final.
Skipped if they are already there, so it is safe on an existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2a7c9d4b816"
down_revision: Union[str, None] = "e8b3f1c7a915"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("users")}


def upgrade() -> None:
    have = _columns()
    if "delete_requested_at" not in have:
        op.add_column("users", sa.Column("delete_requested_at", sa.DateTime(), nullable=True))
    if "delete_after" not in have:
        op.add_column("users", sa.Column("delete_after", sa.DateTime(), nullable=True))
        op.create_index("ix_users_delete_after", "users", ["delete_after"])


def downgrade() -> None:
    have = _columns()
    if "delete_after" in have:
        op.drop_index("ix_users_delete_after", table_name="users")
        op.drop_column("users", "delete_after")
    if "delete_requested_at" in have:
        op.drop_column("users", "delete_requested_at")

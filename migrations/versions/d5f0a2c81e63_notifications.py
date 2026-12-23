"""in-app notifications, preferences, and scheduled send claims

Revision ID: d5f0a2c81e63
Revises: c4a9e1b70d52
Create Date: 2026-12-23

Only new tables. Each one is skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d5f0a2c81e63"
down_revision: Union[str, None] = "c4a9e1b70d52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "notification_prefs" not in have:
        op.create_table(
            "notification_prefs",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("push_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("guardian", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("learning", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("calendar", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("care", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("safety", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("activity", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    if "notifications" not in have:
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="SET NULL"), nullable=True),
            sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("category", sa.String(20), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("body", sa.String(300), nullable=False, server_default=""),
            sa.Column("href", sa.String(200), nullable=True),
            sa.Column("data", sa.JSON(), nullable=True),
            sa.Column("read_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
        op.create_index("ix_notifications_child_id", "notifications", ["child_id"])
        op.create_index("ix_notifications_category", "notifications", ["category"])
        op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
    if "notification_sends" not in have:
        op.create_table(
            "notification_sends",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("ref_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("due_at_utc", sa.DateTime(), nullable=False),
            sa.Column("sent_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("kind", "ref_id", "user_id", "due_at_utc", name="uq_notification_sends_kind_ref_user_due"),
        )


def downgrade() -> None:
    have = _tables()
    if "notification_sends" in have:
        op.drop_table("notification_sends")
    if "notifications" in have:
        op.drop_table("notifications")
    if "notification_prefs" in have:
        op.drop_table("notification_prefs")

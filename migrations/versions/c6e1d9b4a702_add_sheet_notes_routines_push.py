"""add sheet: notes, routines, day items, push tokens, reminder sends

Revision ID: c6e1d9b4a702
Revises: b5d8f3a0c421
Create Date: 2026-12-13

Only new tables. Each one is skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c6e1d9b4a702"
down_revision: Union[str, None] = "b5d8f3a0c421"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "routines" not in have:
        op.create_table(
            "routines",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("pic", sa.String(40), nullable=True),
            sa.Column("coins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("help_level", sa.String(20), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_routines_child_id", "routines", ["child_id"])
    if "routine_steps" not in have:
        op.create_table(
            "routine_steps",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("routine_id", sa.Integer(), sa.ForeignKey("routines.id", ondelete="CASCADE"), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("text", sa.String(200), nullable=False),
            sa.Column("say", sa.String(200), nullable=True),
            sa.Column("pic", sa.String(40), nullable=True),
            sa.Column("photo_url", sa.String(255), nullable=True),
        )
        op.create_index("ix_routine_steps_routine_id", "routine_steps", ["routine_id"])
    if "day_items" not in have:
        op.create_table(
            "day_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("routine_id", sa.Integer(), sa.ForeignKey("routines.id", ondelete="CASCADE"), nullable=True),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("icon", sa.String(40), nullable=True),
            sa.Column("detail", sa.String(200), nullable=True),
            sa.Column("days", sa.JSON(), nullable=True),
            sa.Column("on_date", sa.Date(), nullable=True),
            sa.Column("time_local", sa.String(5), nullable=False),
            sa.Column("timezone", sa.String(64), nullable=False),
            sa.Column("remind", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("remind_before_min", sa.Integer(), nullable=True),
            sa.Column("location", sa.String(200), nullable=True),
            sa.Column("with_name", sa.String(120), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("who", sa.JSON(), nullable=True),
            sa.Column("paused", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_day_items_child_id", "day_items", ["child_id"])
    if "notes" not in have:
        op.create_table(
            "notes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("tag", sa.String(40), nullable=True),
            sa.Column("skill_id", sa.Integer(), sa.ForeignKey("skills.id", ondelete="SET NULL"), nullable=True),
            sa.Column("day_item_id", sa.Integer(), sa.ForeignKey("day_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("happened_on", sa.Date(), nullable=True),
            sa.Column("photo_url", sa.String(255), nullable=True),
            sa.Column("visible_to_family", sa.Boolean(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_notes_child_id", "notes", ["child_id"])
        op.create_index("ix_notes_skill_id", "notes", ["skill_id"])
    if "push_tokens" not in have:
        op.create_table(
            "push_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token", sa.String(255), nullable=False, unique=True),
            sa.Column("device_id", sa.String(100), nullable=True),
            sa.Column("platform", sa.String(20), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(), nullable=False),
            sa.Column("disabled_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_push_tokens_user_id", "push_tokens", ["user_id"])
    if "reminder_sends" not in have:
        op.create_table(
            "reminder_sends",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("day_item_id", sa.Integer(), sa.ForeignKey("day_items.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("due_at_utc", sa.DateTime(), nullable=False),
            sa.Column("sent_at", sa.DateTime(), nullable=False),
            sa.Column("tokens_sent", sa.Integer(), nullable=False, server_default="0"),
            sa.UniqueConstraint("day_item_id", "user_id", "due_at_utc", name="uq_reminder_sends_item_user_due"),
        )


def downgrade() -> None:
    have = _tables()
    for table in ("reminder_sends", "push_tokens", "notes", "day_items", "routine_steps", "routines"):
        if table in have:
            op.drop_table(table)

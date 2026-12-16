"""today, done marks, coins and cheers

Revision ID: e8b3f1c7a915
Revises: c6e1d9b4a702
Create Date: 2026-12-13

New tables plus one new column (routines.bonus). Each step is skipped if it is
already there, so this is safe on an existing database and on an empty one.
children.points (main's game points) is not touched.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e8b3f1c7a915"
down_revision: Union[str, None] = "c6e1d9b4a702"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("cheers", "treat_requests", "rewards", "child_items", "coin_ledger", "coin_requests", "coin_prefs", "occurrences")


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def _user_fk(name: str, ondelete: str = "SET NULL") -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey("users.id", ondelete=ondelete), nullable=True)


def _child_fk() -> sa.Column:
    return sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False)


def upgrade() -> None:
    inspector = _inspector()
    have = set(inspector.get_table_names())
    if "bonus" not in {c["name"] for c in inspector.get_columns("routines")}:
        op.add_column("routines", sa.Column("bonus", sa.Integer(), nullable=False, server_default="0"))
    if "occurrences" not in have:
        op.create_table(
            "occurrences",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("day_item_id", sa.Integer(), sa.ForeignKey("day_items.id", ondelete="CASCADE"), nullable=False),
            _child_fk(),
            sa.Column("routine_id", sa.Integer(), sa.ForeignKey("routines.id", ondelete="SET NULL"), nullable=True),
            sa.Column("on_date", sa.Date(), nullable=False),
            sa.Column("state", sa.String(10), nullable=False),
            sa.Column("help", sa.String(20), nullable=True),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("win", sa.Boolean(), nullable=False, server_default="0"),
            _user_fk("by_user"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("day_item_id", "on_date", name="uq_occurrences_item_date"),
        )
        op.create_index("ix_occurrences_day_item_id", "occurrences", ["day_item_id"])
        op.create_index("ix_occurrences_child_id", "occurrences", ["child_id"])
        op.create_index("ix_occurrences_routine_id", "occurrences", ["routine_id"])
        op.create_index("ix_occurrences_on_date", "occurrences", ["on_date"])
    if "coin_prefs" not in have:
        op.create_table(
            "coin_prefs",
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("coins", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("auto_approve", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("goal_reward_id", sa.Integer(), nullable=True),
            sa.Column("wear", sa.String(40), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
    if "coin_requests" not in have:
        op.create_table(
            "coin_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            _child_fk(),
            sa.Column("routine_id", sa.Integer(), sa.ForeignKey("routines.id", ondelete="SET NULL"), nullable=True),
            sa.Column("day_item_id", sa.Integer(), sa.ForeignKey("day_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("on_date", sa.Date(), nullable=False),
            sa.Column("help_choice", sa.String(10), nullable=False),
            sa.Column("coins", sa.Integer(), nullable=False),
            sa.Column("bonus", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("requested_at", sa.DateTime(), nullable=False),
            _user_fk("decided_by"),
            sa.Column("decided_at", sa.DateTime(), nullable=True),
            sa.Column("decided_via", sa.String(12), nullable=True),
        )
        op.create_index("ix_coin_requests_child_id", "coin_requests", ["child_id"])
        op.create_index("ix_coin_requests_on_date", "coin_requests", ["on_date"])
    if "coin_ledger" not in have:
        op.create_table(
            "coin_ledger",
            sa.Column("id", sa.Integer(), primary_key=True),
            _child_fk(),
            sa.Column("delta", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("ref_id", sa.String(36), nullable=False),
            sa.Column("subject_id", sa.String(40), nullable=False),
            _user_fk("created_by"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("kind", "ref_id", name="uq_coin_ledger_kind_ref"),
        )
        op.create_index("ix_coin_ledger_child_id", "coin_ledger", ["child_id"])
    if "child_items" not in have:
        op.create_table(
            "child_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            _child_fk(),
            sa.Column("item_id", sa.String(40), nullable=False),
            sa.Column("bought_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("child_id", "item_id", name="uq_child_items_child_item"),
        )
        op.create_index("ix_child_items_child_id", "child_items", ["child_id"])
    if "rewards" not in have:
        op.create_table(
            "rewards",
            sa.Column("id", sa.Integer(), primary_key=True),
            _child_fk(),
            sa.Column("name", sa.String(40), nullable=False),
            sa.Column("pic", sa.String(40), nullable=False),
            sa.Column("cost", sa.Integer(), nullable=False),
            sa.Column("giver_label", sa.String(40), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default="1"),
            _user_fk("created_by"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_rewards_child_id", "rewards", ["child_id"])
    if "treat_requests" not in have:
        op.create_table(
            "treat_requests",
            sa.Column("id", sa.String(36), primary_key=True),
            _child_fk(),
            sa.Column("reward_id", sa.Integer(), sa.ForeignKey("rewards.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("asked_at", sa.DateTime(), nullable=False),
            _user_fk("done_by"),
            sa.Column("done_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_treat_requests_child_id", "treat_requests", ["child_id"])
        op.create_index("ix_treat_requests_reward_id", "treat_requests", ["reward_id"])
    if "cheers" not in have:
        op.create_table(
            "cheers",
            sa.Column("id", sa.Integer(), primary_key=True),
            _child_fk(),
            _user_fk("from_user"),
            sa.Column("text", sa.String(300), nullable=True),
            sa.Column("media_url", sa.String(255), nullable=True),
            sa.Column("media_kind", sa.String(10), nullable=True),
            sa.Column("media_type", sa.String(40), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("seen_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_cheers_child_id", "cheers", ["child_id"])


def downgrade() -> None:
    inspector = _inspector()
    have = set(inspector.get_table_names())
    for table in TABLES:
        if table in have:
            op.drop_table(table)
    if "bonus" in {c["name"] for c in inspector.get_columns("routines")}:
        op.drop_column("routines", "bonus")

"""care food, meal check-ins, medicines and dose logs

Revision ID: f1a8c3d92e70
Revises: e9c4b7a21d80
Create Date: 2026-12-22

Only new tables. Each one is skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f1a8c3d92e70"
down_revision: Union[str, None] = "e9c4b7a21d80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "care_safe_foods" not in have:
        op.create_table(
            "care_safe_foods",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_safe_foods_child_id", "care_safe_foods", ["child_id"])
    if "care_mealtime_tips" not in have:
        op.create_table(
            "care_mealtime_tips",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_mealtime_tips_child_id", "care_mealtime_tips", ["child_id"])
    if "care_meal_check_ins" not in have:
        op.create_table(
            "care_meal_check_ins",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("date_iso", sa.String(10), nullable=False),
            sa.Column("feeling", sa.String(32), nullable=False),
            sa.Column("logged_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("logged_by_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("saved_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("child_id", "date_iso", name="uq_care_meal_check_ins_child_date"),
        )
        op.create_index("ix_care_meal_check_ins_child_id", "care_meal_check_ins", ["child_id"])
    if "care_medicines" not in have:
        op.create_table(
            "care_medicines",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("dose", sa.String(120), nullable=False),
            sa.Column("schedule_type", sa.String(20), nullable=False),
            sa.Column("scheduled_time", sa.String(40), nullable=True),
            sa.Column("max_in_24h", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("prescribed_by", sa.String(120), nullable=True),
            sa.Column("notify_parents", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("show_on_lighthouse", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("icon_key", sa.String(40), nullable=False, server_default="medicine"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_medicines_child_id", "care_medicines", ["child_id"])
    if "care_dose_logs" not in have:
        op.create_table(
            "care_dose_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("medicine_id", sa.Integer(), sa.ForeignKey("care_medicines.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dose", sa.String(120), nullable=False),
            sa.Column("logged_at", sa.DateTime(), nullable=False),
            sa.Column("logged_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("logged_by_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_dose_logs_child_id", "care_dose_logs", ["child_id"])
        op.create_index("ix_care_dose_logs_medicine_id", "care_dose_logs", ["medicine_id"])
        op.create_index("ix_care_dose_logs_logged_at", "care_dose_logs", ["logged_at"])


def downgrade() -> None:
    have = _tables()
    for table in (
        "care_dose_logs",
        "care_medicines",
        "care_meal_check_ins",
        "care_mealtime_tips",
        "care_safe_foods",
    ):
        if table in have:
            op.drop_table(table)

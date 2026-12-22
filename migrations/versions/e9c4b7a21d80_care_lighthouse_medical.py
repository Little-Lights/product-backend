"""care lighthouse, allergies, emergency steps and contacts

Revision ID: e9c4b7a21d80
Revises: d4b8e2c71a90
Create Date: 2026-12-22

Only new tables. Each one is skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e9c4b7a21d80"
down_revision: Union[str, None] = "d4b8e2c71a90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "care_lighthouses" not in have:
        op.create_table(
            "care_lighthouses",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("bio", sa.Text(), nullable=False, server_default=""),
            sa.Column("things_loved", sa.JSON(), nullable=False),
            sa.Column("sensory_and_comfort", sa.JSON(), nullable=False),
            sa.Column("daily_care_and_aids", sa.JSON(), nullable=False),
            sa.Column("communication", sa.JSON(), nullable=False),
            sa.Column("phrases", sa.JSON(), nullable=False),
            sa.Column("talk_guidance", sa.Text(), nullable=False, server_default=""),
            sa.Column("gp_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("gp_phone", sa.String(40), nullable=False, server_default=""),
            sa.Column("updated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("child_id", name="uq_care_lighthouses_child_id"),
        )
        op.create_index("ix_care_lighthouses_child_id", "care_lighthouses", ["child_id"])
    if "care_allergies" not in have:
        op.create_table(
            "care_allergies",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("severity", sa.String(20), nullable=False),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.Column("is_food_allergy", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_medicine_allergy", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_allergies_child_id", "care_allergies", ["child_id"])
    if "care_emergency_steps" not in have:
        op.create_table(
            "care_emergency_steps",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("step_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_emergency_steps_child_id", "care_emergency_steps", ["child_id"])
    if "care_emergency_contacts" not in have:
        op.create_table(
            "care_emergency_contacts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("role", sa.String(40), nullable=False),
            sa.Column("phone", sa.String(40), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_emergency_contacts_child_id", "care_emergency_contacts", ["child_id"])


def downgrade() -> None:
    have = _tables()
    for table in ("care_emergency_contacts", "care_emergency_steps", "care_allergies", "care_lighthouses"):
        if table in have:
            op.drop_table(table)

"""care medical history, seizure plan, access events, share token

Revision ID: f2a8c4d91e70
Revises: e1c8a4b70d29
Create Date: 2026-12-23

New tables and columns. Each one is skipped if it already exists, so this is
safe on an existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2a8c4d91e70"
down_revision: Union[str, None] = "e1c8a4b70d29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def _indexes(table: str) -> set:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {index["name"] for index in inspector.get_indexes(table)}


def upgrade() -> None:
    have = _tables()
    if "care_conditions" not in have:
        op.create_table(
            "care_conditions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.Column("kind", sa.String(20), nullable=False, server_default="condition"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_conditions_child_id", "care_conditions", ["child_id"])
    elif "ix_care_conditions_child_id" not in _indexes("care_conditions"):
        op.create_index("ix_care_conditions_child_id", "care_conditions", ["child_id"])

    if "care_seizure_plans" not in have:
        op.create_table(
            "care_seizure_plans",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("banner_title", sa.String(160), nullable=False, server_default=""),
            sa.Column("banner_body", sa.String(240), nullable=False, server_default=""),
            sa.Column("looks_like", sa.JSON(), nullable=False),
            sa.Column("steps", sa.JSON(), nullable=False),
            sa.Column("medicine_location", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "rescue_medicine_id",
                sa.Integer(),
                sa.ForeignKey("care_medicines.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("updated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("child_id", name="uq_care_seizure_plans_child_id"),
        )
        op.create_index("ix_care_seizure_plans_child_id", "care_seizure_plans", ["child_id"])
    elif "ix_care_seizure_plans_child_id" not in _indexes("care_seizure_plans"):
        op.create_index("ix_care_seizure_plans_child_id", "care_seizure_plans", ["child_id"])

    if "care_access_events" not in have:
        op.create_table(
            "care_access_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("actor_name", sa.String(120), nullable=False, server_default=""),
            sa.Column(
                "share_id",
                sa.Integer(),
                sa.ForeignKey("care_share_links.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("detail", sa.String(240), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_access_events_child_id", "care_access_events", ["child_id"])
        op.create_index("ix_care_access_events_created_at", "care_access_events", ["created_at"])
    else:
        if "ix_care_access_events_child_id" not in _indexes("care_access_events"):
            op.create_index("ix_care_access_events_child_id", "care_access_events", ["child_id"])
        if "ix_care_access_events_created_at" not in _indexes("care_access_events"):
            op.create_index("ix_care_access_events_created_at", "care_access_events", ["created_at"])

    if "clinic" not in _columns("care_emergency_contacts"):
        op.add_column("care_emergency_contacts", sa.Column("clinic", sa.String(120), nullable=True))
    if "outcome" not in _columns("day_items"):
        op.add_column("day_items", sa.Column("outcome", sa.String(200), nullable=True))
    if "token_encrypted" not in _columns("care_share_links"):
        op.add_column("care_share_links", sa.Column("token_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    if "token_encrypted" in _columns("care_share_links"):
        op.drop_column("care_share_links", "token_encrypted")
    if "outcome" in _columns("day_items"):
        op.drop_column("day_items", "outcome")
    if "clinic" in _columns("care_emergency_contacts"):
        op.drop_column("care_emergency_contacts", "clinic")
    have = _tables()
    if "care_access_events" in have:
        op.drop_table("care_access_events")
    if "care_seizure_plans" in have:
        op.drop_table("care_seizure_plans")
    if "care_conditions" in have:
        op.drop_table("care_conditions")

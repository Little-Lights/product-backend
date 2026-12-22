"""care calm plan, journey moments, documents and care notes

Revision ID: a2d7e4b91c30
Revises: f1a8c3d92e70
Create Date: 2026-12-22

Only new tables. Each one is skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a2d7e4b91c30"
down_revision: Union[str, None] = "f1a8c3d92e70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "care_calm_plans" not in have:
        op.create_table(
            "care_calm_plans",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("signs", sa.JSON(), nullable=False),
            sa.Column("what_helps", sa.JSON(), nullable=False),
            sa.Column("try_saying", sa.JSON(), nullable=False),
            sa.Column("please_dont", sa.Text(), nullable=False, server_default=""),
            sa.Column("updated_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("child_id", name="uq_care_calm_plans_child_id"),
        )
        op.create_index("ix_care_calm_plans_child_id", "care_calm_plans", ["child_id"])
    if "care_journey_moments" not in have:
        op.create_table(
            "care_journey_moments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("body", sa.Text(), nullable=False, server_default=""),
            sa.Column("tag", sa.String(32), nullable=False),
            sa.Column("date_iso", sa.String(10), nullable=False),
            sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("author_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("photo_key", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_journey_moments_child_id", "care_journey_moments", ["child_id"])
    if "care_documents" not in have:
        op.create_table(
            "care_documents",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("category", sa.String(32), nullable=False),
            sa.Column("source", sa.String(120), nullable=False, server_default=""),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("file_key", sa.String(500), nullable=True),
            sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("page_count", sa.Integer(), nullable=True),
            sa.Column("added_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("added_by_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_documents_child_id", "care_documents", ["child_id"])
    if "care_notes" not in have:
        op.create_table(
            "care_notes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("title", sa.String(160), nullable=False),
            sa.Column("body", sa.Text(), nullable=False, server_default=""),
            sa.Column("tag", sa.String(32), nullable=False),
            sa.Column("visibility", sa.String(32), nullable=False, server_default="parents"),
            sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("author_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_care_notes_child_id", "care_notes", ["child_id"])


def downgrade() -> None:
    have = _tables()
    for table in ("care_notes", "care_documents", "care_journey_moments", "care_calm_plans"):
        if table in have:
            op.drop_table(table)

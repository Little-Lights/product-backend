"""care observations

Revision ID: c4a9e1b70d52
Revises: b3e8f5c02d41
Create Date: 2026-12-23

Only a new table. Skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4a9e1b70d52"
down_revision: Union[str, None] = "b3e8f5c02d41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if "care_observations" in _tables():
        return
    op.create_table(
        "care_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("period_start", sa.String(10), nullable=False),
        sa.Column("mood", sa.String(32), nullable=False),
        sa.Column("sleep", sa.String(32), nullable=False),
        sa.Column("communication", sa.String(40), nullable=False),
        sa.Column("meals", sa.String(32), nullable=False),
        sa.Column("behaviour", sa.String(40), nullable=False),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("author_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("child_id", "kind", "period_start", name="uq_care_observations_child_kind_period"),
    )
    op.create_index("ix_care_observations_child_id", "care_observations", ["child_id"])


def downgrade() -> None:
    if "care_observations" in _tables():
        op.drop_table("care_observations")

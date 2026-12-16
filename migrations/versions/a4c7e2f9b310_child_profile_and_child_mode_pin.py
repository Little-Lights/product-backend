"""child profile fields and the child mode PIN

Adds pronouns, calls_you, story, story_note, loves, communication and
communication_note to children, and the child_mode_pins table (one hashed PIN
per family). Every step checks first, so it is safe on an empty or an existing
database.

Revision ID: a4c7e2f9b310
Revises: f3a9c6b2d1e8
Create Date: 2026-12-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4c7e2f9b310"
down_revision: Union[str, Sequence[str], None] = "f3a9c6b2d1e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHILD_COLUMNS = (
    ("pronouns", sa.String(length=40)),
    ("calls_you", sa.String(length=40)),
    ("story", sa.JSON()),
    ("story_note", sa.Text()),
    ("loves", sa.JSON()),
    ("communication", sa.JSON()),
    ("communication_note", sa.Text()),
)


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    existing = _columns("children")
    for name, column_type in _CHILD_COLUMNS:
        if name not in existing:
            op.add_column("children", sa.Column(name, column_type, nullable=True))

    if not sa.inspect(op.get_bind()).has_table("child_mode_pins"):
        op.create_table(
            "child_mode_pins",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("profile_id", sa.Integer(), nullable=False),
            sa.Column("pin_hash", sa.String(length=255), nullable=False),
            sa.Column("set_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["set_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("profile_id"),
        )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("child_mode_pins"):
        op.drop_table("child_mode_pins")
    existing = _columns("children")
    for name, _ in reversed(_CHILD_COLUMNS):
        if name in existing:
            op.drop_column("children", name)

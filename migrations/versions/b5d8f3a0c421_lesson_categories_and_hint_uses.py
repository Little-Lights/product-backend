"""lesson categories list and hint use

Adds skills.category_ids (extra categories; the main one stays in
skills.category_id), hint and answer counts on game_attempts, and the
game_hint_uses table. No categories are created here; admins add them in /admin.
Every step checks first, so it is safe on an empty or an existing database.

Revision ID: b5d8f3a0c421
Revises: a4c7e2f9b310
Create Date: 2026-12-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b5d8f3a0c421"
down_revision: Union[str, Sequence[str], None] = "a4c7e2f9b310"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ATTEMPT_COLUMNS = (
    ("hints_used", sa.Column("hints_used", sa.Integer(), nullable=False, server_default="0")),
    ("hint_question_ids", sa.Column("hint_question_ids", sa.JSON(), nullable=True)),
    ("correct_answers", sa.Column("correct_answers", sa.Integer(), nullable=True)),
    ("total_questions", sa.Column("total_questions", sa.Integer(), nullable=True)),
)


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "category_ids" not in _columns("skills"):
        op.add_column("skills", sa.Column("category_ids", sa.JSON(), nullable=True))
    existing = _columns("game_attempts")
    for name, column in _ATTEMPT_COLUMNS:
        if name not in existing:
            op.add_column("game_attempts", column)
    if not sa.inspect(op.get_bind()).has_table("game_hint_uses"):
        op.create_table(
            "game_hint_uses",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("child_id", sa.Integer(), nullable=False),
            sa.Column("question_id", sa.Integer(), nullable=False),
            sa.Column("attempt_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["child_id"], ["children.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["question_id"], ["game_questions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["attempt_id"], ["game_attempts.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_game_hint_uses_child_question", "game_hint_uses", ["child_id", "question_id"], unique=False
        )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("game_hint_uses"):
        op.drop_index("ix_game_hint_uses_child_question", table_name="game_hint_uses")
        op.drop_table("game_hint_uses")
    existing = _columns("game_attempts")
    for name, _ in reversed(_ATTEMPT_COLUMNS):
        if name in existing:
            op.drop_column("game_attempts", name)
    if "category_ids" in _columns("skills"):
        op.drop_column("skills", "category_ids")

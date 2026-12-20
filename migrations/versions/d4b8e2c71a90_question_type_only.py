"""question type only

A game is a set of questions. The type lives on each question, not on the
game. Existing questions already have question_type from the previous
revision. This drops games.game_type and requires question_type.

Revision ID: d4b8e2c71a90
Revises: c8e2a1b94d70
Create Date: 2026-12-20
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4b8e2c71a90"
down_revision: Union[str, Sequence[str], None] = "c8e2a1b94d70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "question_type" in _columns("game_questions"):
        op.execute(
            """
            UPDATE game_questions
            SET question_type = 'QUIZ'
            WHERE question_type IS NULL
            """
        )
        op.alter_column("game_questions", "question_type", nullable=False)
    if "game_type" in _columns("games"):
        op.drop_column("games", "game_type")


def downgrade() -> None:
    if "game_type" not in _columns("games"):
        op.add_column(
            "games",
            sa.Column("game_type", sa.Enum(name="gametype", create_type=False), nullable=True),
        )
        op.execute(
            """
            UPDATE games AS game
            SET game_type = question.question_type
            FROM game_questions AS question
            WHERE question.game_id = game.id
            """
        )
        op.alter_column("games", "game_type", nullable=False)
    if "question_type" in _columns("game_questions"):
        op.alter_column("game_questions", "question_type", nullable=True)

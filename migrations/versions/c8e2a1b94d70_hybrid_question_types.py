"""hybrid question types

Each game question can have its own type, so one quiz can mix text choices,
picture choices, spelling, and drawing. Existing questions copy the game type.
HYBRID is added to gametype for games whose questions are mixed.

Revision ID: c8e2a1b94d70
Revises: a7c3e9d1b528
Create Date: 2026-12-20
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c8e2a1b94d70"
down_revision: Union[str, Sequence[str], None] = "a7c3e9d1b528"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    op.execute("ALTER TYPE gametype ADD VALUE IF NOT EXISTS 'HYBRID'")
    if "question_type" not in _columns("game_questions"):
        op.add_column(
            "game_questions",
            sa.Column("question_type", sa.Enum(name="gametype", create_type=False), nullable=True),
        )
    op.execute(
        """
        UPDATE game_questions AS question
        SET question_type = game.game_type
        FROM games AS game
        WHERE question.game_id = game.id
          AND question.question_type IS NULL
        """
    )


def downgrade() -> None:
    if "question_type" in _columns("game_questions"):
        op.drop_column("game_questions", "question_type")

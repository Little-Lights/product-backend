"""Pip mini-game plays

Revision ID: a7c3e9d1b528
Revises: f2a7c9d4b816
Create Date: 2026-12-14

One new table for rain, wash-hands and snack plays. Nothing else changes.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9d1b528"
down_revision: Union[str, None] = "f2a7c9d4b816"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "mini_game_plays",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("game_key", sa.String(length=20), nullable=False),
        sa.Column("won", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("mini_game_plays")

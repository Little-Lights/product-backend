"""learn game packs

Studio chat publishes extra Count with Pip stops and word/rhyme/theme packs.

Revision ID: d7f3b8e02a15
Revises: c5e2a7d91f04
Create Date: 2026-12-31
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d7f3b8e02a15"
down_revision: Union[str, Sequence[str], None] = "c5e2a7d91f04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "learn_game_packs" in inspector.get_table_names():
        return
    op.create_table(
        "learn_game_packs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("game_slug", sa.String(80), sa.ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("parent_description", sa.String(240), nullable=False, server_default=""),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="live"),
        sa.Column("scope", sa.String(20), nullable=False, server_default="catalog"),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_learn_game_packs_game_slug", "learn_game_packs", ["game_slug"])
    op.create_index("ix_learn_game_packs_owner_user_id", "learn_game_packs", ["owner_user_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "learn_game_packs" in inspector.get_table_names():
        op.drop_table("learn_game_packs")

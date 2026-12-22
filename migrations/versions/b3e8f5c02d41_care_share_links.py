"""care share links

Revision ID: b3e8f5c02d41
Revises: a2d7e4b91c30
Create Date: 2026-12-22

Only a new table. Skipped if it already exists, so this is safe on an
existing database and on an empty one.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3e8f5c02d41"
down_revision: Union[str, None] = "a2d7e4b91c30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "care_share_links" not in have:
        op.create_table(
            "care_share_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("recipient", sa.String(120), nullable=False),
            sa.Column("expiry", sa.String(20), nullable=False),
            sa.Column("sections", sa.JSON(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=True),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("view_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_opened_at", sa.DateTime(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_by_name", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("token_hash", name="uq_care_share_links_token_hash"),
        )
        op.create_index("ix_care_share_links_child_id", "care_share_links", ["child_id"])
        op.create_index("ix_care_share_links_token_hash", "care_share_links", ["token_hash"])


def downgrade() -> None:
    if "care_share_links" in _tables():
        op.drop_table("care_share_links")

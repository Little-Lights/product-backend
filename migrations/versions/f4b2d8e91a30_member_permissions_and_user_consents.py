"""member permissions and user consents

Adds a nullable JSON permissions column to invitations for per-member custom
access overrides, and creates the user_consents table to record privacy policy
and terms agreements. Every step checks first so it is safe on any database.

Revision ID: f4b2d8e91a30
Revises: f2a8c4d91e70
Create Date: 2026-12-26
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4b2d8e91a30"
down_revision: Union[str, Sequence[str], None] = "f2a8c4d91e70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("invitations") and "permissions" not in _columns("invitations"):
        op.add_column("invitations", sa.Column("permissions", sa.JSON(), nullable=True))

    if not inspector.has_table("user_consents"):
        op.create_table(
            "user_consents",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("privacy_policy_version", sa.String(length=40), nullable=False),
            sa.Column("terms_accepted_at", sa.DateTime(), nullable=True),
            sa.Column("privacy_accepted_at", sa.DateTime(), nullable=True),
            sa.Column("data_processing_agreed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("product_updates_agreed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id"),
        )
        op.create_index(op.f("ix_user_consents_user_id"), "user_consents", ["user_id"], unique=True)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("user_consents"):
        op.drop_index(op.f("ix_user_consents_user_id"), table_name="user_consents")
        op.drop_table("user_consents")
    if inspector.has_table("invitations") and "permissions" in _columns("invitations"):
        op.drop_column("invitations", "permissions")

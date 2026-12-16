"""family, invites and photos

Adds the four app roles to roletype, invite expiry/cancel/accept times and a
label, the invite_requests table, and avatar_art_id on profiles and children.
Every step checks first, so it is safe on an empty or an existing database.

Revision ID: f3a9c6b2d1e8
Revises: e7a4c2d91f30
Create Date: 2026-12-13
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f3a9c6b2d1e8"
down_revision: Union[str, Sequence[str], None] = "e7a4c2d91f30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_ROLES = ("FAMILY", "CARER", "THERAPIST", "SCHOOL")
_INVITE_COLUMNS = (
    ("expires_at", sa.DateTime()),
    ("revoked_at", sa.DateTime()),
    ("accepted_at", sa.DateTime()),
    ("label", sa.String(length=80)),
)


def _columns(table: str) -> set:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # New enum values must be committed before anything can use them.
        with op.get_context().autocommit_block():
            for name in _NEW_ROLES:
                op.execute(f"ALTER TYPE roletype ADD VALUE IF NOT EXISTS '{name}'")

    existing = _columns("invitations")
    for name, column_type in _INVITE_COLUMNS:
        if name not in existing:
            op.add_column("invitations", sa.Column(name, column_type, nullable=True))

    for table in ("profiles", "children"):
        if "avatar_art_id" not in _columns(table):
            op.add_column(table, sa.Column("avatar_art_id", sa.String(length=40), nullable=True))

    if not sa.inspect(op.get_bind()).has_table("invite_requests"):
        op.create_table(
            "invite_requests",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("requester_name", sa.String(length=80), nullable=False),
            sa.Column("requester_email", sa.String(length=255), nullable=False),
            sa.Column("parent_email", sa.String(length=255), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("handled_at", sa.DateTime(), nullable=True),
            sa.Column("outcome", sa.String(length=20), nullable=True),
            sa.Column("handled_by", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["handled_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_invite_requests_parent_email"), "invite_requests", ["parent_email"], unique=False)
        op.create_index(
            op.f("ix_invite_requests_requester_email"), "invite_requests", ["requester_email"], unique=False
        )


def downgrade() -> None:
    """Postgres cannot drop enum values, so the four new role names stay in roletype."""
    if sa.inspect(op.get_bind()).has_table("invite_requests"):
        op.drop_index(op.f("ix_invite_requests_requester_email"), table_name="invite_requests")
        op.drop_index(op.f("ix_invite_requests_parent_email"), table_name="invite_requests")
        op.drop_table("invite_requests")
    for table in ("children", "profiles"):
        if "avatar_art_id" in _columns(table):
            op.drop_column(table, "avatar_art_id")
    existing = _columns("invitations")
    for name, _ in reversed(_INVITE_COLUMNS):
        if name in existing:
            op.drop_column("invitations", name)

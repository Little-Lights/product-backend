"""skill created by

Adds skills.created_by so a lesson can belong to the user who made it in studio.
Existing library lessons stay empty and remain official catalogue lessons.

Revision ID: b2d8f1c40e57
Revises: a9c1e4b70d28
Create Date: 2026-12-27
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b2d8f1c40e57"
down_revision: Union[str, Sequence[str], None] = "a9c1e4b70d28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("skills")}
    if "created_by" not in columns:
        with op.batch_alter_table("skills") as batch_op:
            batch_op.add_column(sa.Column("created_by", sa.Integer(), nullable=True))
            batch_op.create_foreign_key(
                "fk_skills_created_by_users",
                "users",
                ["created_by"],
                ["id"],
                ondelete="SET NULL",
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("skills")}
    if "created_by" in columns:
        with op.batch_alter_table("skills") as batch_op:
            batch_op.drop_constraint("fk_skills_created_by_users", type_="foreignkey")
            batch_op.drop_column("created_by")

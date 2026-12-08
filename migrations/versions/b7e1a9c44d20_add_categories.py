"""add categories

Revision ID: b7e1a9c44d20
Revises: 049b2c6ea3e1
Create Date: 2026-12-09 01:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e1a9c44d20"
down_revision: Union[str, Sequence[str], None] = "049b2c6ea3e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("thumbnail_url", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    with op.batch_alter_table("skills") as batch_op:
        batch_op.add_column(sa.Column("category_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_skills_category_id",
            "categories",
            ["category_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.alter_column("category_id", nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("skills") as batch_op:
        batch_op.drop_constraint("fk_skills_category_id", type_="foreignkey")
        batch_op.drop_column("category_id")
    op.drop_table("categories")

"""initial tables

Revision ID: 1f6fc6fc70e5
Revises: c1ecbd3700db
Create Date: 2026-12-03 14:48:10.177017

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1f6fc6fc70e5'
down_revision: Union[str, Sequence[str], None] = 'c1ecbd3700db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    child_columns = {col["name"] for col in sa.inspect(bind).get_columns("Childs")}
    # Column may already exist if a previous upgrade added it and then rolled
    # the revision back. SQLite commits some DDL outside the Alembic transaction.
    if "categories" not in child_columns:
        op.add_column("Childs", sa.Column("categories", sa.JSON(), nullable=True))

    with op.batch_alter_table("profiles") as batch_op:
        batch_op.alter_column(
            "role",
            existing_type=sa.VARCHAR(length=8),
            type_=sa.Enum("PARENT", "GUARDIAN", "EXTERNAL_ACCESS", name="roletype"),
            existing_nullable=True,
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("profiles") as batch_op:
        batch_op.alter_column(
            "role",
            existing_type=sa.Enum("PARENT", "GUARDIAN", "EXTERNAL_ACCESS", name="roletype"),
            type_=sa.VARCHAR(length=8),
            existing_nullable=True,
        )
    op.drop_column("Childs", "categories")

"""skill age range

Adds age_min and age_max on skills so the library and home feed can filter by
the child's age.

Revision ID: a9c1e4b70d28
Revises: f4b2d8e91a30
Create Date: 2026-12-27
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9c1e4b70d28"
down_revision: Union[str, Sequence[str], None] = "f4b2d8e91a30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("skills")}
    with op.batch_alter_table("skills") as batch_op:
        if "age_min" not in columns:
            batch_op.add_column(sa.Column("age_min", sa.Integer(), nullable=True))
        if "age_max" not in columns:
            batch_op.add_column(sa.Column("age_max", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("skills") as batch_op:
        batch_op.drop_column("age_max")
        batch_op.drop_column("age_min")

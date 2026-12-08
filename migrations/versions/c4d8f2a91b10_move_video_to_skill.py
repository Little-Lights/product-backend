"""move video url from steps to skills

Revision ID: c4d8f2a91b10
Revises: b7e1a9c44d20
Create Date: 2026-12-09 01:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d8f2a91b10"
down_revision: Union[str, Sequence[str], None] = "b7e1a9c44d20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("skills") as batch_op:
        batch_op.add_column(sa.Column("video_url", sa.String(length=255), nullable=True))
    with op.batch_alter_table("steps") as batch_op:
        batch_op.drop_column("video_url")


def downgrade() -> None:
    with op.batch_alter_table("steps") as batch_op:
        batch_op.add_column(sa.Column("video_url", sa.String(length=255), nullable=True))
    with op.batch_alter_table("skills") as batch_op:
        batch_op.drop_column("video_url")

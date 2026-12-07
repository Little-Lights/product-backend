"""invitation role and child

Revision ID: a1c8e4b27d90
Revises: e053d5215ba5
Create Date: 2026-12-07 16:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c8e4b27d90'
down_revision: Union[str, Sequence[str], None] = 'e053d5215ba5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('invitations') as batch_op:
        batch_op.add_column(sa.Column('child_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column(
            'role',
            sa.Enum('PARENT', 'GUARDIAN', 'EXTERNAL_ACCESS', name='roletype'),
            nullable=False,
            server_default='GUARDIAN',
        ))
        batch_op.create_foreign_key(
            'fk_invitations_child_id',
            'children',
            ['child_id'],
            ['id'],
            ondelete='CASCADE',
        )


def downgrade() -> None:
    with op.batch_alter_table('invitations') as batch_op:
        batch_op.drop_constraint('fk_invitations_child_id', type_='foreignkey')
        batch_op.drop_column('role')
        batch_op.drop_column('child_id')

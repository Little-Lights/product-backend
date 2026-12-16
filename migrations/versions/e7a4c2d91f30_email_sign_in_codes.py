"""email sign-in codes and rate limits

Revision ID: e7a4c2d91f30
Revises: c4d8f2a91b10
Create Date: 2026-12-13 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e7a4c2d91f30"
down_revision: Union[str, Sequence[str], None] = "c4d8f2a91b10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OTP_INDEX = "ix_verification_otps_email_purpose"
RATE_INDEX = "ix_rate_limits_window_start"


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    """Additive only: new nullable/defaulted columns and a new table."""
    columns = {col["name"] for col in _inspector().get_columns("verification_otps")}
    with op.batch_alter_table("verification_otps") as batch_op:
        if "purpose" not in columns:
            batch_op.add_column(sa.Column("purpose", sa.String(length=20), nullable=True))
        if "code_hash" not in columns:
            batch_op.add_column(sa.Column("code_hash", sa.String(length=64), nullable=True))
        if "attempts" not in columns:
            batch_op.add_column(sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
        if "consumed_at" not in columns:
            batch_op.add_column(sa.Column("consumed_at", sa.DateTime(), nullable=True))
    if OTP_INDEX not in {ix["name"] for ix in _inspector().get_indexes("verification_otps")}:
        op.create_index(OTP_INDEX, "verification_otps", ["email", "purpose"], unique=False)

    if "rate_limits" not in _inspector().get_table_names():
        op.create_table(
            "rate_limits",
            sa.Column("key", sa.String(length=200), nullable=False),
            sa.Column("window_start", sa.DateTime(), nullable=False),
            sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("key"),
        )
        op.create_index(RATE_INDEX, "rate_limits", ["window_start"], unique=False)


def downgrade() -> None:
    if "rate_limits" in _inspector().get_table_names():
        op.drop_index(RATE_INDEX, table_name="rate_limits")
        op.drop_table("rate_limits")
    if OTP_INDEX in {ix["name"] for ix in _inspector().get_indexes("verification_otps")}:
        op.drop_index(OTP_INDEX, table_name="verification_otps")
    columns = {col["name"] for col in _inspector().get_columns("verification_otps")}
    with op.batch_alter_table("verification_otps") as batch_op:
        for name in ("consumed_at", "attempts", "code_hash", "purpose"):
            if name in columns:
                batch_op.drop_column(name)

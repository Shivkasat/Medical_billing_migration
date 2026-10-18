"""sales.doctor_name + sales.doctor_reg_no (optional doctor on a bill)

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-17

Hand-written (no alembic in the assistant sandbox): TWO nullable columns added to `sales` (ADD COLUMN, no default, no
backfill - old rows stay NULL). Nothing is dropped or rewritten. Must stay identical to Sale in app/models/business.py.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('doctor_name', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('doctor_reg_no', sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_column('doctor_reg_no')
        batch_op.drop_column('doctor_name')

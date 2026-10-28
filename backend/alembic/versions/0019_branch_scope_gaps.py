"""branch scope gaps: draft_bills.branch_id + tenant_audit_logs.branch_id

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-28

Additive only. Both columns are NULL-able and are NOT backfilled: an old held bill / an old audit row has no honest branch, so
it stays NULL, which the read scope treats as the shop's DEFAULT branch (never assigned to an arbitrary branch).
New held bills and new audit rows are tagged with the branch they were made in.
Downgrade drops only these two columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0019'
down_revision: Union[str, None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ('draft_bills', 'tenant_audit_logs')


def upgrade() -> None:
    for table in _TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
            batch_op.create_index(batch_op.f(f'ix_{table}_branch_id'), ['branch_id'], unique=False)
            batch_op.create_foreign_key(f'fk_{table}_branch_id_branches', 'branches', ['branch_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    for table in reversed(_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(f'fk_{table}_branch_id_branches', type_='foreignkey')
            batch_op.drop_index(batch_op.f(f'ix_{table}_branch_id'))
            batch_op.drop_column('branch_id')

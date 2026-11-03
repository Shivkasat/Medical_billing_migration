"""expenses: shop expense entries (rent, salary, electricity...) for Net Profit + the expense.* permissions

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-03

Additive only: ONE new table (expenses) and four new permission rows (expense.view / create / edit / delete).
Nothing existing is altered, dropped or rewritten. Nobody is granted the new permissions (there was no old code for this feature):
the shop owner always passes every check and ticks them per role in the role editor.
`reports.expense` (a retired mobile-shop era code, removed by 0016) is NOT brought back; this feature uses its own expense.* codes.
Downgrade drops the table and removes the four permission rows (and any role_permissions pointing at them).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0023'
down_revision: Union[str, None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen on purpose: a migration must not change when app code changes.
_PERMS = (
    ('expense.view', 'Expense', 'View'),
    ('expense.create', 'Expense', 'Create'),
    ('expense.edit', 'Expense', 'Edit'),
    ('expense.delete', 'Expense', 'Delete'),
)
_CODES = [c for c, _, _ in _PERMS]


def upgrade() -> None:
    op.create_table(
        'expenses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('branch_id', sa.Integer(), nullable=True),
        sa.Column('expense_date', sa.Date(), nullable=False),
        sa.Column('category', sa.String(length=60), nullable=False),
        sa.Column('amount', sa.Float(), nullable=False),
        sa.Column('payment_mode', sa.String(length=20), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by', sa.String(length=120), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('expenses', schema=None) as b:
        b.create_index(b.f('ix_expenses_branch_id'), ['branch_id'], unique=False)
        b.create_index(b.f('ix_expenses_client_id'), ['client_id'], unique=False)
        b.create_index('ix_expenses_client_date', ['client_id', 'expense_date'], unique=False)

    bind = op.get_bind()
    for code, module, label in _PERMS:
        if not bind.execute(sa.text('SELECT 1 FROM permissions WHERE code = :c'), {'c': code}).first():
            bind.execute(sa.text('INSERT INTO permissions (code, module, label) VALUES (:c, :m, :l)'),
                         {'c': code, 'm': module, 'l': label})


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text('DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code IN :codes)')
        .bindparams(sa.bindparam('codes', expanding=True)), {'codes': _CODES})
    bind.execute(sa.text('DELETE FROM permissions WHERE code IN :codes').bindparams(sa.bindparam('codes', expanding=True)), {'codes': _CODES})
    with op.batch_alter_table('expenses', schema=None) as b:
        b.drop_index('ix_expenses_client_date')
        b.drop_index(b.f('ix_expenses_client_id'))
        b.drop_index(b.f('ix_expenses_branch_id'))
    op.drop_table('expenses')

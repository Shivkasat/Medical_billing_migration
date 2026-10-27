"""branches: branches + user_branches tables, plan / client branch limits, sales.branch_id (+ backfill)

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-27

Additive only (no drop, no rename, no data rewrite of existing money columns):
  * NEW tables `branches` and `user_branches`.
  * subscription_plans.max_branches   NOT NULL, server default 1  -> every existing plan allows exactly 1 branch.
  * clients.max_branches              NULL = follow the plan (Super Admin override).
  * sales.branch_id                   NULL allowed, FK branches.id ON DELETE SET NULL.
  * Backfill: every existing client gets ONE default branch ("Main Store", code MAIN) and every existing sale is
    pointed at its client's default branch. Stock, batches, purchases and all amounts are NOT touched, so single-branch
    shops behave exactly as before.
Downgrade removes only what this revision added.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0014'
down_revision: Union[str, None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'branches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('address', sa.Text(), nullable=True),
        sa.Column('phone', sa.String(length=20), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'code', name='uq_branch_code_per_client'),
        sa.UniqueConstraint('client_id', 'name', name='uq_branch_name_per_client'),
    )
    with op.batch_alter_table('branches', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_branches_client_id'), ['client_id'], unique=False)

    op.create_table(
        'user_branches',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('branch_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.ForeignKeyConstraint(['user_id'], ['tenant_users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'branch_id', name='uq_user_branch'),
    )
    with op.batch_alter_table('user_branches', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_user_branches_branch_id'), ['branch_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_user_branches_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_user_branches_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('subscription_plans', schema=None) as batch_op:
        batch_op.add_column(sa.Column('max_branches', sa.Integer(), server_default='1', nullable=False))
    with op.batch_alter_table('clients', schema=None) as batch_op:
        batch_op.add_column(sa.Column('max_branches', sa.Integer(), nullable=True))
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.add_column(sa.Column('branch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_sales_branch_id'), ['branch_id'], unique=False)
        batch_op.create_foreign_key('fk_sales_branch_id_branches', 'branches', ['branch_id'], ['id'], ondelete='SET NULL')

    # Backfill: one default branch per existing client, then point existing sales at it.
    bind = op.get_bind()
    bind.execute(sa.text(
        "INSERT INTO branches (client_id, name, code, status, is_default, created_at) "
        "SELECT id, 'Main Store', 'MAIN', 'active', :is_default, CURRENT_TIMESTAMP FROM clients"
    ), {"is_default": True})
    bind.execute(sa.text(
        "UPDATE sales SET branch_id = ("
        "SELECT b.id FROM branches b WHERE b.client_id = sales.client_id AND b.is_default = :is_default)"
    ), {"is_default": True})


def downgrade() -> None:
    with op.batch_alter_table('sales', schema=None) as batch_op:
        batch_op.drop_constraint('fk_sales_branch_id_branches', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_sales_branch_id'))
        batch_op.drop_column('branch_id')
    with op.batch_alter_table('clients', schema=None) as batch_op:
        batch_op.drop_column('max_branches')
    with op.batch_alter_table('subscription_plans', schema=None) as batch_op:
        batch_op.drop_column('max_branches')
    with op.batch_alter_table('user_branches', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_user_branches_user_id'))
        batch_op.drop_index(batch_op.f('ix_user_branches_client_id'))
        batch_op.drop_index(batch_op.f('ix_user_branches_branch_id'))
    op.drop_table('user_branches')
    with op.batch_alter_table('branches', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_branches_client_id'))
    op.drop_table('branches')

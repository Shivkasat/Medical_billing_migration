"""custom website manager: website_versions + website_packages

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-28

Additive only (two NEW tables, nothing existing is altered). They hold uploaded frontend ZIP versions + inspection reports -
no business data. Downgrade drops both tables.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0020'
down_revision: Union[str, None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'website_versions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('version_no', sa.Integer(), nullable=False),
        sa.Column('label', sa.String(length=120), nullable=True),
        sa.Column('original_filename', sa.String(length=200), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('detected_type', sa.String(length=24), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('deployment_status', sa.String(length=16), nullable=False),
        sa.Column('is_current', sa.Boolean(), nullable=False),
        sa.Column('report', sa.Text(), nullable=False),
        sa.Column('uploaded_by', sa.String(length=120), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'version_no', name='uq_website_version_no'),
    )
    with op.batch_alter_table('website_versions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_website_versions_client_id'), ['client_id'], unique=False)

    op.create_table(
        'website_packages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('version_id', sa.Integer(), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.ForeignKeyConstraint(['version_id'], ['website_versions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('version_id'),
    )
    with op.batch_alter_table('website_packages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_website_packages_client_id'), ['client_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('website_packages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_website_packages_client_id'))
    op.drop_table('website_packages')
    with op.batch_alter_table('website_versions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_website_versions_client_id'))
    op.drop_table('website_versions')

"""website manager react-first: build log + env fingerprint on website_builds, website_build_env

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-01

Additive only: one NEW table (website_build_env: per-client VITE_* build variables) and two NULLABLE columns on website_builds
(log, env_sha256). Nothing is dropped or rewritten, no existing publication / version / file row is touched, and rows written by
0020 / 0021 stay valid (log and env_sha256 are NULL for them). Existing Next.js uploads keep their data; they simply cannot be built again.
Downgrade removes the new table and the two columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0022'
down_revision: Union[str, None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'website_build_env',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('value', sa.String(length=500), nullable=False),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'name', name='uq_website_build_env_name'),
    )
    with op.batch_alter_table('website_build_env', schema=None) as b:
        b.create_index(b.f('ix_website_build_env_client_id'), ['client_id'], unique=False)
    with op.batch_alter_table('website_builds', schema=None) as b:
        b.add_column(sa.Column('log', sa.Text(), nullable=True))
        b.add_column(sa.Column('env_sha256', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('website_builds', schema=None) as b:
        b.drop_column('env_sha256')
        b.drop_column('log')
    with op.batch_alter_table('website_build_env', schema=None) as b:
        b.drop_index(b.f('ix_website_build_env_client_id'))
    op.drop_table('website_build_env')

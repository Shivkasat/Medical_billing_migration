"""custom website manager release 1: website_builds, website_files, website_publications, website_publish_events

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-29

Additive only (four NEW tables; nothing existing is altered). Downgrade drops them (published sites go back to the built-in storefront).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0021'
down_revision: Union[str, None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _client_fk():
    return sa.ForeignKeyConstraint(['client_id'], ['clients.id'])


def upgrade() -> None:
    op.create_table(
        'website_builds',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('version_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('queued_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('claimed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('file_count', sa.Integer(), nullable=False),
        sa.Column('total_bytes', sa.Integer(), nullable=False),
        sa.Column('manifest_sha256', sa.String(length=64), nullable=True),
        sa.Column('requested_by', sa.String(length=120), nullable=True),
        _client_fk(),
        sa.ForeignKeyConstraint(['version_id'], ['website_versions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('version_id'),
    )
    with op.batch_alter_table('website_builds', schema=None) as b:
        b.create_index(b.f('ix_website_builds_client_id'), ['client_id'], unique=False)

    op.create_table(
        'website_files',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('version_id', sa.Integer(), nullable=False),
        sa.Column('path', sa.String(length=400), nullable=False),
        sa.Column('content_type', sa.String(length=80), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('inline_hashes', sa.Text(), nullable=True),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        _client_fk(),
        sa.ForeignKeyConstraint(['version_id'], ['website_versions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('version_id', 'path', name='uq_website_file_path'),
    )
    with op.batch_alter_table('website_files', schema=None) as b:
        b.create_index(b.f('ix_website_files_client_id'), ['client_id'], unique=False)
        b.create_index(b.f('ix_website_files_version_id'), ['version_id'], unique=False)

    op.create_table(
        'website_publications',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('version_id', sa.Integer(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('published_by', sa.String(length=120), nullable=True),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_version_id', sa.Integer(), nullable=True),
        _client_fk(),
        sa.ForeignKeyConstraint(['version_id'], ['website_versions.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', name='uq_website_publication_client'),
    )
    with op.batch_alter_table('website_publications', schema=None) as b:
        b.create_index(b.f('ix_website_publications_client_id'), ['client_id'], unique=False)

    op.create_table(
        'website_publish_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('from_version_id', sa.Integer(), nullable=True),
        sa.Column('to_version_id', sa.Integer(), nullable=True),
        sa.Column('from_version_no', sa.Integer(), nullable=True),
        sa.Column('to_version_no', sa.Integer(), nullable=True),
        sa.Column('actor', sa.String(length=120), nullable=True),
        sa.Column('ip_address', sa.String(length=64), nullable=True),
        sa.Column('reason', sa.String(length=300), nullable=True),
        sa.Column('detail', sa.String(length=900), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        _client_fk(),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('website_publish_events', schema=None) as b:
        b.create_index(b.f('ix_website_publish_events_client_id'), ['client_id'], unique=False)


def downgrade() -> None:
    for table in ('website_publish_events', 'website_publications', 'website_files', 'website_builds'):
        with op.batch_alter_table(table, schema=None) as b:
            b.drop_index(b.f(f'ix_{table}_client_id'))
            if table == 'website_files':
                b.drop_index(b.f('ix_website_files_version_id'))
        op.drop_table(table)

"""S7: admin TOTP columns and the releases register

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('admin_users', sa.Column('totp_secret_enc', sa.String(length=200), nullable=True))
    op.add_column('admin_users', sa.Column('mfa_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('admin_users', sa.Column('mfa_last_step', sa.BigInteger(), nullable=True))
    op.create_table('releases',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('version', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=10), nullable=False),
    sa.Column('min_supported_version', sa.String(length=40), nullable=False),
    sa.Column('db_schema_revision', sa.String(length=40), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('installer_sha256', sa.String(length=64), nullable=False),
    sa.Column('installer_size', sa.BigInteger(), nullable=False),
    sa.Column('released_at', sa.String(length=30), nullable=False),
    sa.Column('signed_by_kid', sa.String(length=60), nullable=False),
    sa.Column('manifest', sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), 'postgresql'), nullable=False),
    sa.Column('registered_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('registered_by', sa.String(length=80), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('version', 'channel', name='uq_releases_version_channel')
    )


def downgrade() -> None:
    op.drop_table('releases')
    op.drop_column('admin_users', 'mfa_last_step')
    op.drop_column('admin_users', 'mfa_enabled')
    op.drop_column('admin_users', 'totp_secret_enc')

"""customer_contacts, notification_logs, reminder_* (email invoices + payment reminders)

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-20

Hand-written: SIX new tables, create_table only - no existing table or row is touched. Must stay identical to
app/models/notifications.py (tests/test_migrations.py drift check).
Chain: 0006 -> 0007 (storefront) -> 0008 (storefront photos) -> 0009 (this file).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0009'
down_revision: Union[str, None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ts(name, nullable=True):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table('customer_contacts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=False),
        sa.Column('email', sa.String(length=254), nullable=True),
        sa.Column('email_opt_out', sa.Boolean(), nullable=False),
        _ts('opt_out_at'), _ts('created_at'), _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'phone', name='uq_contact_phone_per_client'))
    with op.batch_alter_table('customer_contacts', schema=None) as b:
        b.create_index(b.f('ix_customer_contacts_client_id'), ['client_id'], unique=False)

    op.create_table('reminder_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('automation_on', sa.Boolean(), nullable=False),
        sa.Column('channel_email', sa.Boolean(), nullable=False),
        sa.Column('channel_whatsapp', sa.Boolean(), nullable=False),
        sa.Column('credit_days', sa.Integer(), nullable=False),
        sa.Column('language', sa.String(length=2), nullable=False),
        sa.Column('subject_tpl', sa.String(length=200), nullable=True),
        sa.Column('greeting_tpl', sa.String(length=200), nullable=True),
        sa.Column('body_tpl', sa.Text(), nullable=True),
        sa.Column('signature_tpl', sa.Text(), nullable=True),
        sa.Column('attach_invoices', sa.Boolean(), nullable=False),
        sa.Column('timezone', sa.String(length=50), nullable=False),
        sa.Column('send_time', sa.String(length=5), nullable=False),
        sa.Column('active_days', sa.String(length=20), nullable=False),
        sa.Column('max_reminders', sa.Integer(), nullable=False),
        sa.Column('min_gap_days', sa.Integer(), nullable=False),
        sa.Column('daily_limit', sa.Integer(), nullable=False),
        sa.Column('quiet_start', sa.String(length=5), nullable=False),
        sa.Column('quiet_end', sa.String(length=5), nullable=False),
        sa.Column('require_approval', sa.Boolean(), nullable=False),
        _ts('created_at'), _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', name='uq_reminder_settings_per_client'))
    with op.batch_alter_table('reminder_settings', schema=None) as b:
        b.create_index(b.f('ix_reminder_settings_client_id'), ['client_id'], unique=False)

    op.create_table('reminder_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('trigger', sa.String(length=12), nullable=False),
        sa.Column('offset_days', sa.Integer(), nullable=False),
        sa.Column('repeat_days', sa.Integer(), nullable=True),
        sa.Column('channel', sa.String(length=10), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('last_run_on', sa.Date(), nullable=True),
        _ts('created_at'), _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.PrimaryKeyConstraint('id'))
    with op.batch_alter_table('reminder_rules', schema=None) as b:
        b.create_index(b.f('ix_reminder_rules_client_id'), ['client_id'], unique=False)

    op.create_table('reminder_campaigns',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('audience', sa.String(length=10), nullable=False),
        sa.Column('status', sa.String(length=18), nullable=False),
        sa.Column('channel_email', sa.Boolean(), nullable=False),
        sa.Column('channel_whatsapp', sa.Boolean(), nullable=False),
        _ts('scheduled_at'),
        sa.Column('rule_id', sa.Integer(), nullable=True),
        sa.Column('idempotency_key', sa.String(length=120), nullable=False),
        sa.Column('template_json', sa.Text(), nullable=True),
        sa.Column('attach_invoices', sa.Boolean(), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        _ts('started_at'), _ts('completed_at'), _ts('created_at'), _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.ForeignKeyConstraint(['rule_id'], ['reminder_rules.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by'], ['tenant_users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'idempotency_key', name='uq_campaign_idem_per_client'))
    with op.batch_alter_table('reminder_campaigns', schema=None) as b:
        b.create_index(b.f('ix_reminder_campaigns_client_id'), ['client_id'], unique=False)
        b.create_index(b.f('ix_reminder_campaigns_status'), ['status'], unique=False)
        b.create_index(b.f('ix_reminder_campaigns_scheduled_at'), ['scheduled_at'], unique=False)

    op.create_table('notification_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=10), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('sale_id', sa.Integer(), nullable=True),
        sa.Column('campaign_id', sa.Integer(), nullable=True),
        sa.Column('customer_phone', sa.String(length=20), nullable=True),
        sa.Column('customer_name', sa.String(length=120), nullable=True),
        sa.Column('to_address', sa.String(length=254), nullable=True),
        sa.Column('subject', sa.String(length=250), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('provider_message_id', sa.String(length=120), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('error', sa.String(length=300), nullable=True),
        sa.Column('idempotency_key', sa.String(length=160), nullable=True),
        _ts('created_at'), _ts('sent_at'), _ts('delivered_at'), _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.ForeignKeyConstraint(['sale_id'], ['sales.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['campaign_id'], ['reminder_campaigns.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('client_id', 'idempotency_key', name='uq_notification_idem_per_client'))
    with op.batch_alter_table('notification_logs', schema=None) as b:
        b.create_index(b.f('ix_notification_logs_client_id'), ['client_id'], unique=False)
        b.create_index(b.f('ix_notification_logs_sale_id'), ['sale_id'], unique=False)
        b.create_index(b.f('ix_notification_logs_campaign_id'), ['campaign_id'], unique=False)
        b.create_index(b.f('ix_notification_logs_customer_phone'), ['customer_phone'], unique=False)
        b.create_index(b.f('ix_notification_logs_status'), ['status'], unique=False)
        b.create_index(b.f('ix_notification_logs_provider_message_id'), ['provider_message_id'], unique=False)
        b.create_index(b.f('ix_notification_logs_created_at'), ['created_at'], unique=False)

    op.create_table('reminder_recipients',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('campaign_id', sa.Integer(), nullable=False),
        sa.Column('customer_phone', sa.String(length=20), nullable=False),
        sa.Column('customer_name', sa.String(length=120), nullable=True),
        sa.Column('channel', sa.String(length=10), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('skip_reason', sa.String(length=60), nullable=True),
        sa.Column('amount_snapshot', sa.Float(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('send_round', sa.Integer(), nullable=False),
        _ts('next_attempt_at'), _ts('locked_at'),
        sa.Column('log_id', sa.Integer(), nullable=True),
        sa.Column('error', sa.String(length=300), nullable=True),
        _ts('updated_at'),
        sa.Column('client_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
        sa.ForeignKeyConstraint(['campaign_id'], ['reminder_campaigns.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['log_id'], ['notification_logs.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('campaign_id', 'customer_phone', 'channel', name='uq_recipient_per_campaign_channel'))
    with op.batch_alter_table('reminder_recipients', schema=None) as b:
        b.create_index(b.f('ix_reminder_recipients_client_id'), ['client_id'], unique=False)
        b.create_index(b.f('ix_reminder_recipients_campaign_id'), ['campaign_id'], unique=False)
        b.create_index(b.f('ix_reminder_recipients_status'), ['status'], unique=False)


def downgrade() -> None:
    op.drop_table('reminder_recipients')
    op.drop_table('notification_logs')
    op.drop_table('reminder_campaigns')
    op.drop_table('reminder_rules')
    op.drop_table('reminder_settings')
    op.drop_table('customer_contacts')

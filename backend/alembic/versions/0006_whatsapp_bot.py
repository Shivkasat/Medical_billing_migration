"""whatsapp_connections + whatsapp_messages (WhatsApp enquiry bot)

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-18

Hand-written: TWO new tables, create_table only - no existing table or row is touched. Must stay identical to
WhatsAppConnection / WhatsAppMessage in app/models/whatsapp.py (tests/test_migrations.py drift check; scripts/check_models).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('whatsapp_connections',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('phone_number_id', sa.String(length=40), nullable=False),
    sa.Column('waba_id', sa.String(length=40), nullable=True),
    sa.Column('display_phone_number', sa.String(length=40), nullable=True),
    sa.Column('verified_name', sa.String(length=200), nullable=True),
    sa.Column('access_token_enc', sa.Text(), nullable=True),
    sa.Column('token_hint', sa.String(length=10), nullable=True),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('show_price', sa.Boolean(), nullable=False),
    sa.Column('show_quantity', sa.Boolean(), nullable=False),
    sa.Column('daily_reply_limit', sa.Integer(), nullable=False),
    sa.Column('last_webhook_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_id', name='uq_whatsapp_one_number_per_client'),
    sa.UniqueConstraint('phone_number_id', name='uq_whatsapp_phone_number_id')
    )
    with op.batch_alter_table('whatsapp_connections', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_whatsapp_connections_client_id'), ['client_id'], unique=False)

    op.create_table('whatsapp_messages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('wa_message_id', sa.String(length=200), nullable=False),
    sa.Column('direction', sa.String(length=3), nullable=False),
    sa.Column('customer_wa_id', sa.String(length=30), nullable=False),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('outcome', sa.String(length=30), nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('client_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('client_id', 'wa_message_id', name='uq_whatsapp_msg_per_client')
    )
    with op.batch_alter_table('whatsapp_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_whatsapp_messages_client_id'), ['client_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_whatsapp_messages_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_whatsapp_messages_customer_wa_id'), ['customer_wa_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('whatsapp_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_whatsapp_messages_customer_wa_id'))
        batch_op.drop_index(batch_op.f('ix_whatsapp_messages_created_at'))
        batch_op.drop_index(batch_op.f('ix_whatsapp_messages_client_id'))

    op.drop_table('whatsapp_messages')
    with op.batch_alter_table('whatsapp_connections', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_whatsapp_connections_client_id'))

    op.drop_table('whatsapp_connections')

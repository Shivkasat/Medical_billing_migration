"""ensure the Reminders (notifications.*) permission rows exist

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-28

Data-only, idempotent. Databases that applied the first version of 0017 (or were seeded before the email-reminder
feature) can lack the notifications.* rows, so the role editor showed no "Reminders" card. Inserts any missing row and
re-words existing ones. Nobody held the missing codes, so nobody is granted anything: the owner ticks them per role.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0018'
down_revision: Union[str, None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ROWS = (
    ('notifications.view', 'Reminders', 'View Reminders'),
    ('notifications.invoice_email', 'Reminders', 'Email Invoices'),
    ('notifications.send', 'Reminders', 'Send Reminders'),
    ('notifications.manage', 'Reminders', 'Manage Reminder Settings & Automation'),
)


def upgrade() -> None:
    bind = op.get_bind()
    for code, module, label in _ROWS:
        if bind.execute(sa.text('SELECT 1 FROM permissions WHERE code = :c'), {'c': code}).first():
            bind.execute(sa.text('UPDATE permissions SET module = :m, label = :l WHERE code = :c'),
                         {'m': module, 'l': label, 'c': code})
        else:
            bind.execute(sa.text('INSERT INTO permissions (code, module, label) VALUES (:c, :m, :l)'),
                         {'c': code, 'm': module, 'l': label})


def downgrade() -> None:
    pass   # rows are part of the supported catalog; nothing to undo

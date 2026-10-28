"""role editor: separate Website, WhatsApp and Reminders permission modules

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-28

Data-only. Adds website.* and whatsapp.* permission rows (and notifications.* if an old install lacks them) and re-words the notifications.* rows (module "Reminders").
Nobody loses access: every role that held the old code (settings.view/edit, billing.view/create) gets the matching
new code, copied ONLY for rows created by this revision (re-running does nothing; later un-ticks are respected).
Downgrade removes the new rows and restores the old wording; access then falls back to the old codes, which remain.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0017'
down_revision: Union[str, None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (code, module, label, copy-from-code or None)   Frozen on purpose.
_NEW = (
    ('website.view', 'Website', 'View Website Settings', 'settings.view'),
    ('website.edit', 'Website', 'Edit Website', 'settings.edit'),
    ('website.orders_view', 'Website', 'View Online Orders', 'billing.view'),
    ('website.orders_manage', 'Website', 'Manage Online Orders', 'billing.create'),
    ('whatsapp.view', 'WhatsApp', 'View WhatsApp Settings', 'settings.view'),
    ('whatsapp.edit', 'WhatsApp', 'Edit WhatsApp Settings', 'settings.edit'),
)
_REWORD = (   # code, new module, new label, old module, old label
    ('notifications.view', 'Reminders', 'View Reminders', 'Notifications', 'View'),
    ('notifications.invoice_email', 'Reminders', 'Email Invoices', 'Notifications', 'Invoice Email'),
    ('notifications.send', 'Reminders', 'Send Reminders', 'Notifications', 'Send'),
    ('notifications.manage', 'Reminders', 'Manage Reminder Settings & Automation', 'Notifications', 'Manage'),
)


def upgrade() -> None:
    bind = op.get_bind()
    # Installs seeded before the email-reminder feature have no notifications.* rows at all: create them (nobody held
    # them, so nobody is granted them - the owner ticks them in the role editor). Existing rows are only re-worded below.
    for code, module, label, _om, _ol in _REWORD:
        if not bind.execute(sa.text('SELECT 1 FROM permissions WHERE code = :c'), {'c': code}).first():
            bind.execute(sa.text('INSERT INTO permissions (code, module, label) VALUES (:c, :m, :l)'),
                         {'c': code, 'm': module, 'l': label})
    for code, module, label, src in _NEW:
        if bind.execute(sa.text('SELECT 1 FROM permissions WHERE code = :c'), {'c': code}).first():
            continue
        bind.execute(sa.text('INSERT INTO permissions (code, module, label) VALUES (:c, :m, :l)'),
                     {'c': code, 'm': module, 'l': label})
        bind.execute(sa.text(
            'INSERT INTO role_permissions (role_id, permission_id) '
            'SELECT rp.role_id, (SELECT id FROM permissions WHERE code = :new) '
            'FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id WHERE p.code = :src'),
            {'new': code, 'src': src})
    for code, module, label, _om, _ol in _REWORD:
        bind.execute(sa.text('UPDATE permissions SET module = :m, label = :l WHERE code = :c'),
                     {'m': module, 'l': label, 'c': code})


def downgrade() -> None:
    bind = op.get_bind()
    codes = [c for c, _, _, _ in _NEW]
    bind.execute(sa.text('DELETE FROM role_permissions WHERE permission_id IN '
                         '(SELECT id FROM permissions WHERE code IN :codes)')
                 .bindparams(sa.bindparam('codes', expanding=True)), {'codes': codes})
    bind.execute(sa.text('DELETE FROM permissions WHERE code IN :codes')
                 .bindparams(sa.bindparam('codes', expanding=True)), {'codes': codes})
    for code, _m, _l, old_module, old_label in _REWORD:
        bind.execute(sa.text('UPDATE permissions SET module = :m, label = :l WHERE code = :c'),
                     {'m': old_module, 'l': old_label, 'c': code})

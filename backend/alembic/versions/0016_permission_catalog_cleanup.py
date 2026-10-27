"""permission catalog cleanup: retire permissions that no route / page / test uses

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-27

Data-only (no schema change). Existing installs keep every permission row that the application checks, so every valid
role assignment survives untouched. Only the retired mobile-shop-era codes below are deleted, together with their
role_permissions rows. None of them is enforced by any backend route or frontend guard, so removing them cannot change
what any employee is allowed to do (they only showed up as checkboxes that did nothing).

Idempotent: a second run (or a fresh database that never had these rows) deletes nothing.
Downgrade re-creates the catalog rows only; which roles had ticked them is not recoverable (they granted nothing).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = '0016'
down_revision: Union[str, None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Frozen copy on purpose: a migration must not change when app code changes.
_RETIRED = (
    ('reports.expense', 'Reports', 'Expense'),
    ('repair_module.view', 'Repair Module', 'View'),
    ('repair_module.create', 'Repair Module', 'Create'),
    ('repair_module.edit', 'Repair Module', 'Edit'),
    ('warranty_module.view', 'Warranty Module', 'View'),
    ('warranty_module.create', 'Warranty Module', 'Create'),
    ('warranty_module.edit', 'Warranty Module', 'Edit'),
    ('barcode.use', 'Barcode', 'Use'),
    ('barcode.generate', 'Barcode', 'Generate'),
    ('gst.edit', 'GST', 'Edit'),
    ('discount.apply', 'Discount', 'Apply'),
    ('price_editing.edit', 'Price Editing', 'Edit'),
    ('import.use', 'Import', 'Use'),
)
_CODES = [c for c, _, _ in _RETIRED]


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text('DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code IN :codes)')
        .bindparams(sa.bindparam('codes', expanding=True)),
        {'codes': _CODES},
    )
    bind.execute(
        sa.text('DELETE FROM permissions WHERE code IN :codes').bindparams(sa.bindparam('codes', expanding=True)),
        {'codes': _CODES},
    )


def downgrade() -> None:
    bind = op.get_bind()
    for code, module, label in _RETIRED:
        exists = bind.execute(sa.text('SELECT 1 FROM permissions WHERE code = :c'), {'c': code}).first()
        if not exists:
            bind.execute(
                sa.text('INSERT INTO permissions (code, module, label) VALUES (:c, :m, :l)'),
                {'c': code, 'm': module, 'l': label},
            )

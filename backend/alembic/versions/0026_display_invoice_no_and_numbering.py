"""display invoice number (immutable once issued) + per-device numbering counters (S5d, R2)

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-23

WHAT IT DOES (additive; nothing existing is renamed, dropped or rewritten except the new column):
  * `sales.display_invoice_no` String(60): the number that was PRINTED for the customer. Every existing row gets exactly its current `invoice_no` (one UPDATE). A row whose
    internal key carries the S5c clash marker `~xxxx` (4 hex characters, unique key only) gets the number WITHOUT the marker: that is what its issuing device printed.
    No `invoice_no` is touched, so no printed number changes (proven by tests/test_sync_s5d_migration.py with the exact strings).
  * An UPDATE trigger (PostgreSQL and SQLite) that REFUSES to change `display_invoice_no` once it is set (NULL -> value is allowed, so a row written outside the ORM
    can be filled later by the sweep). The ORM has the same rule (models/sync.py).
  * `numbering_counters`: the last number a device issued per day (core/numbering.py). Empty after the migration; the generator also reads the highest number in `sales`.

PostgreSQL 13+ (nothing here needs more than 11: plpgsql trigger, EXECUTE FUNCTION). Not run on the real cloud database (Test 17 NOT RUN).
BACKUP / ROLLBACK PLAN (also in docs/local-first/DECISIONS.md D16): take a backup first (desktop: the mandatory pre-migrate backup; cloud: RDS snapshot / pg_dump -Fc), run the
migration on a COPY of it (scripts/migration_rehearsal.py does restore + upgrade + checks + downgrade and prints timings), then on the real database in a maintenance window.
Rollback = `alembic downgrade 0025` (drops the trigger, the table and the column; the printed numbers are untouched because `invoice_no` was never modified) or a restore of the backup.
Cost: one UPDATE over `sales` (about as much as the sync_uuid backfill of 0025 for that table); measured in docs/local-first/migration_0026_volume.json.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0026'
down_revision: Union[str, None] = '0025'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("now()")


def _strip_marker(no: str) -> str:
    head, sep, tail = no.rpartition("~")
    return head if sep and len(tail) == 4 and all(c in "0123456789abcdef" for c in tail) else no


def upgrade() -> None:
    bind = op.get_bind()
    pg = bind.dialect.name == "postgresql"
    ts = lambda name, **kw: sa.Column(name, sa.DateTime(timezone=True), **kw)

    op.add_column('sales', sa.Column('display_invoice_no', sa.String(60), nullable=True))
    op.execute(sa.text("UPDATE sales SET display_invoice_no = invoice_no WHERE display_invoice_no IS NULL"))
    for rid, no in bind.execute(sa.text("SELECT id, invoice_no FROM sales WHERE invoice_no LIKE '%~%'")).fetchall():       # the S5c marker: key only, never part of the printed number
        shown = _strip_marker(no)
        if shown != no:
            bind.execute(sa.text("UPDATE sales SET display_invoice_no = :d WHERE id = :i"), {"d": shown, "i": rid})
    op.create_index('ix_sales_display_invoice_no', 'sales', ['client_id', 'display_invoice_no'])

    op.create_table('numbering_counters',
        sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False), sa.Column('scope', sa.String(12), nullable=False),
        sa.Column('day', sa.String(8), nullable=False), sa.Column('last_no', sa.Integer(), nullable=False, server_default='0'),
        ts('updated_at', nullable=False, server_default=NOW), sa.PrimaryKeyConstraint('client_id', 'scope', 'day'))

    if pg:
        op.execute(sa.text("""
            CREATE OR REPLACE FUNCTION sales_display_no_immutable() RETURNS trigger AS $$
            BEGIN
              IF OLD.display_invoice_no IS NOT NULL AND NEW.display_invoice_no IS DISTINCT FROM OLD.display_invoice_no THEN
                RAISE EXCEPTION 'display_invoice_no is immutable once issued (sales.id=%)', OLD.id;
              END IF;
              RETURN NEW;
            END $$ LANGUAGE plpgsql"""))
        op.execute(sa.text("CREATE TRIGGER trg_sales_display_no_immutable BEFORE UPDATE OF display_invoice_no ON sales FOR EACH ROW EXECUTE FUNCTION sales_display_no_immutable()"))
    else:
        op.execute(sa.text("""
            CREATE TRIGGER trg_sales_display_no_immutable BEFORE UPDATE OF display_invoice_no ON sales
            WHEN OLD.display_invoice_no IS NOT NULL AND NEW.display_invoice_no IS NOT OLD.display_invoice_no
            BEGIN SELECT RAISE(ABORT, 'display_invoice_no is immutable once issued'); END"""))


def downgrade() -> None:
    pg = op.get_bind().dialect.name == "postgresql"
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_sales_display_no_immutable ON sales" if pg else "DROP TRIGGER IF EXISTS trg_sales_display_no_immutable"))
    if pg:
        op.execute(sa.text("DROP FUNCTION IF EXISTS sales_display_no_immutable()"))
    op.drop_table('numbering_counters')
    op.drop_index('ix_sales_display_invoice_no', table_name='sales')
    op.drop_column('sales', 'display_invoice_no')

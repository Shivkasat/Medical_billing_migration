"""Fresh and populated-copy migration gates on an isolated PostgreSQL 16 cluster.

No installed shop or configured cloud database is used. Evidence contains hashes,
counts and scratch identity, not connection credentials.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
from pathlib import Path

os.environ['APP_ENV'] = 'testing'
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ['SECRET_KEY'] = 'isolated-release-validation-only'

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from app.desktop.pg_manager import PgSettings, PostgresManager
from app.desktop.migrate import alembic_config
from app.core.provisioning import create_client_with_owner, default_trial_expiry
from app.models.platform import SubscriptionPlan
from app.models.tenant import Permission
from app.models.branch import Branch
from scripts.lan_load.migration_volume import load
from scripts.migration_rehearsal import rehearse


def snapshot(engine):
    result = {}
    with engine.connect() as connection:
        for name in ('products', 'sales', 'sale_items', 'inventory_movements'):
            rows = [dict(row._mapping) for row in connection.execute(text(f'SELECT * FROM "{name}" ORDER BY id'))]
            for row in rows:
                row.pop('tablets_per_strip', None)
            result[name] = {'rows': len(rows), 'sha256': hashlib.sha256(json.dumps(rows, sort_keys=True, default=str).encode()).hexdigest()}
        result['revision'] = connection.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
    return result


def run(work: Path, pg_bin: Path):
    work = work.resolve()
    if work.exists() and any(work.iterdir()):
        raise RuntimeError('Use a new empty scratch work directory')
    work.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    if port in (5432, 54329):
        raise RuntimeError('Refusing reserved database port')
    manager = PostgresManager(PgSettings.from_environment({'MEDVERSE_HOME': str(work / 'home'), 'MEDVERSE_PG_BIN': str(pg_bin), 'MEDVERSE_PG_PORT': str(port)}))
    if work not in manager.s.pgdata.resolve().parents:
        raise RuntimeError('Cluster escaped scratch directory')
    report = {'scratch_port': port, 'head_expected': '0034'}
    engine = None
    try:
        manager.ensure_running()
        engine = create_engine(manager.database_url())
        config = alembic_config(manager.database_url())
        command.upgrade(config, '0034')
        report['fresh'] = snapshot(engine)
        command.check(config)
        report['fresh_drift_check'] = 'passed'
        print('Fresh PostgreSQL upgrade to 0034 and Alembic drift check passed.', flush=True)
        with Session(engine) as db:
            Permission.seed_defaults(db)
            plan = SubscriptionPlan(name='QA only', price_monthly=100, max_users=50, max_products=10000, max_bills_per_month=100000,
                                    cloud_backup=True, advanced_reports=True, barcode_module=True, multi_user=True)
            db.add(plan); db.commit()
            shop = create_client_with_owner(db, shop_name='Release QA Pharmacy', owner_name='QA owner', mobile='9990000000', email=None,
                address=None, gst_number=None, plan_id=plan.id, subscription_expiry=default_trial_expiry(), username='qaowner',
                password='release-validation-fixture-only', is_trial=False, created_by_type='super_admin', created_by_id=1)
            cid = shop.id
            branch = db.query(Branch).filter_by(client_id=cid, is_default=True).one().id
        report['fixture'] = load(engine, cid, branch, products=20, sales=40, items_per_sale=3)
        command.downgrade(config, '0033')
        before = snapshot(engine)
        # Creating the disposable copy requires the scratch cluster admin. Keep the
        # real application role restricted; never grant it CREATEDB for a rehearsal.
        admin_url = make_url(manager.database_url()).set(username=manager.s.admin_role, password=manager.admin_password()).render_as_string(hide_password=False)
        report['existing_copy'] = rehearse(admin_url, from_rev='0033', to_rev='0034', pg_bin=str(pg_bin), workdir=work/'rehearsal')
        command.upgrade(config, '0034')
        after = snapshot(engine)
        before.pop('revision'); after.pop('revision')
        report['existing_data_unchanged'] = before == after
        command.check(config)
        report['existing_drift_check'] = 'passed'
        report['ok'] = bool(report['fresh']['revision'] == '0034' and report['existing_copy']['ok'] and report['existing_data_unchanged'])
        print('Populated 0033 backup/copy/upgrade/downgrade/re-upgrade and data retention checked.', flush=True)
        return report
    finally:
        if engine is not None: engine.dispose()
        try:
            manager.stop(mode='fast', timeout=30)
            report['scratch_stopped'] = not manager.status().running
        except Exception:
            report['scratch_stopped'] = False
        (work/'report.json').write_text(json.dumps(report, indent=2, default=str)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--pg-bin', type=Path, required=True)
    args = parser.parse_args()
    outcome = run(args.work, args.pg_bin)
    raise SystemExit(0 if outcome['ok'] and outcome['scratch_stopped'] else 1)

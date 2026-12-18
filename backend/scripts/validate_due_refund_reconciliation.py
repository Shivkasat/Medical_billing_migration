"""Check whether returning unpaid goods reduces the original outstanding balance.

Uses only an isolated local test shop. Exit 1 is a release-gate failure, not a
request to change existing accounting policy or production customer records.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

os.environ.update(APP_ENV="testing", DATABASE_URL="sqlite:///:memory:", SECRET_KEY="isolated-release-validation-only")
from scripts.lan_load.harness import Biller, Install


def run(work: Path, pg_bin: Path):
    work = work.resolve()
    if work.exists() and any(work.iterdir()):
        raise RuntimeError("Use a new empty scratch directory")
    work.mkdir(parents=True, exist_ok=True)
    install = Install(work / "home", str(pg_bin.resolve()))
    biller = None
    report = {}
    try:
        install.start(180)
        tenant = install.seed()
        biller = Biller(install)
        biller.login()
        status, branches = biller.get("/api/branches")
        assert status == 200
        biller.c.headers["X-Branch-Id"] = str(branches["default_branch_id"])
        product = install.new_product(tenant, "QA unpaid return", [("DUE", 10, 90)])
        status, sale = biller.sell(product, qty=2)
        assert status == 200, sale
        status, before = biller.get(f"/api/sales/{sale['sale_id']}")
        assert status == 200
        item = before["items"][0]
        status, refund = biller.post(f"/api/sales/{sale['sale_id']}/refund", {
            "items": [{"sale_item_id": item["id"], "quantity": 1}], "reason": "QA unpaid return",
        })
        assert status == 200, refund
        status, after = biller.get(f"/api/sales/{sale['sale_id']}")
        assert status == 200
        expected = round(before["balance"] - refund["refund_amount"], 2)
        report.update(original_balance=before["balance"], refund_amount=refund["refund_amount"],
                      expected_credit_adjusted_balance=expected, observed_balance=after["balance"],
                      stock=install.sql("SELECT stock_qty FROM products WHERE id=%s", (product,))[0][0],
                      ok=after["balance"] == expected)
        print(json.dumps(report), flush=True)
        return report
    finally:
        if biller:
            biller.close()
        install.cleanup()
        report["scratch_stopped"] = not install.manager().status().running
        (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--pg-bin", required=True, type=Path)
    options = parser.parse_args()
    result = run(options.work, options.pg_bin)
    raise SystemExit(0 if result["ok"] and result["scratch_stopped"] else 1)

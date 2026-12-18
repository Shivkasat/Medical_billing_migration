"""Three independent HTTPS sessions against a fresh local PostgreSQL LAN service.

This is a simulated three-terminal consistency gate, not three physical PCs or a
power-cut test. Uses the existing signed test-licence fixture only in a scratch home.
"""
from __future__ import annotations
import argparse
import json
import os
import uuid
from pathlib import Path

os.environ['APP_ENV']='testing'
os.environ['DATABASE_URL']='sqlite:///:memory:'
os.environ['SECRET_KEY']='isolated-release-validation-only'

from scripts.lan_load.harness import Install, make_billers, parallel, audit


def run(work: Path, pg_bin: Path):
    work=work.resolve()
    if work.exists() and any(work.iterdir()):raise RuntimeError('Use a new empty work directory')
    work.mkdir(parents=True,exist_ok=True)
    inst=Install(work/'home',str(pg_bin.resolve()))
    report={'physical_terminals':False,'simulated_sessions':3,'checks':[]}
    try:
        inst.start(180);cid=inst.seed()
        billers=make_billers(inst,3)
        def check(name,ok,details):
            report['checks'].append({'name':name,'ok':bool(ok),'details':details})
            print(name+': '+('PASS' if ok else 'FAIL'),flush=True)
        pid=inst.new_product(cid,'QA three counters',[('A',10,30),('B',10,60),('C',20,90)])
        def sales(biller):return [biller.sell(pid) for _ in range(10)]
        rows=[row for group in parallel([lambda b=b:sales(b) for b in billers],workers=3) for row in group]
        stock=inst.sql('SELECT stock_qty FROM products WHERE id=%s',(pid,))[0][0]
        invoice_ids=[body.get('sale_id') for status,body in rows if status==200]
        batches=dict(inst.sql('SELECT batch_no,qty_remaining FROM product_batches WHERE product_id=%s',(pid,)))
        check('three_sessions_30_sales_FEFO',all(status==200 for status,_ in rows) and len(set(invoice_ids))==30 and stock==10 and batches=={'A':0,'B':0,'C':10},
              {'successes':len(invoice_ids),'distinct_sales':len(set(invoice_ids)),'stock':stock,'batches':batches,
               'failed_responses':[{'status':status,'body':body} for status,body in rows if status!=200]})
        last=inst.new_product(cid,'QA last unit',[('LAST',1,60)])
        rows=parallel([lambda b=b:b.sell(last) for b in billers],workers=3)
        left=inst.sql('SELECT stock_qty FROM products WHERE id=%s',(last,))[0][0]
        check('last_unit_race',sum(status==200 for status,_ in rows)==1 and all(status in (200,400,409) for status,_ in rows) and left==0,
              {'statuses':[status for status,_ in rows],'stock':left})
        idem=inst.new_product(cid,'QA same request',[('IDEM',10,60)])
        key=str(uuid.uuid4())
        rows=parallel([lambda b=b:b.sell(idem,key=key) for b in billers],workers=3)
        initial_statuses=[status for status,_ in rows]
        # Concurrent callers may correctly see 409 while the first request is
        # pending. Once committed, retries must replay that one sale unchanged.
        replay=[b.sell(idem,key=key) for b in billers]
        ids=[body.get('sale_id') for status,body in replay if status==200]
        left=inst.sql('SELECT stock_qty FROM products WHERE id=%s',(idem,))[0][0]
        mismatch=billers[0].sell(idem,qty=2,key=key)[0]
        check('same_idempotency_key_three_sessions',all(status in (200,409) for status in initial_statuses) and len(ids)==3 and len(set(ids))==1 and left==9 and mismatch==422,
              {'initial_statuses':initial_statuses,'replay_statuses':[s for s,_ in replay],'distinct_sales':len(set(ids)),'stock':left,'changed_payload_status':mismatch})
        returned=inst.new_product(cid,'QA return race',[('RETURN',10,60)])
        status,body=billers[0].sell(returned,qty=2)
        if status!=200:raise RuntimeError('Refund fixture sale failed')
        sid=body['sale_id'];iid=inst.sql('SELECT id FROM sale_items WHERE sale_id=%s',(sid,))[0][0]
        rows=parallel([lambda b=b:b.post(f'/api/sales/{sid}/refund',{'items':[{'sale_item_id':iid,'quantity':1}]}) for b in billers],workers=3)
        left=inst.sql('SELECT stock_qty FROM products WHERE id=%s',(returned,))[0][0]
        check('concurrent_repeat_refund_cap',sum(status==200 for status,_ in rows)==2 and sum(status==400 for status,_ in rows)==1 and left==10,
              {'statuses':[status for status,_ in rows],'stock':left})
        invariants=audit(inst,cid)
        check('stock_and_ledger_invariants',not invariants['violations'],invariants)
        report['ok']=all(row['ok'] for row in report['checks'])
        return report
    finally:
        for biller in inst.__dict__.get('_pool',[]):biller.close()
        inst.cleanup()
        report['scratch_stopped']=not inst.manager().status().running
        (work/'report.json').write_text(json.dumps(report,indent=2,default=str)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',required=True,type=Path);parser.add_argument('--pg-bin',required=True,type=Path)
    args=parser.parse_args();result=run(args.work,args.pg_bin)
    raise SystemExit(0 if result['ok'] and result['scratch_stopped'] else 1)

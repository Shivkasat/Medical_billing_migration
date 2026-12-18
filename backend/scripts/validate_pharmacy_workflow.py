"""Isolated API operating-day rehearsal; no physical printer or live pharmacy.

Purchases, mixed GST cash/due billing, payments, return, PDF, expense, cash closing,
backup verification and restore into a disposable copy all use the actual service.
"""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import zlib

os.environ.update(APP_ENV='testing',DATABASE_URL='sqlite:///:memory:',SECRET_KEY='isolated-release-validation-only')
from app.desktop.backup import BackupService
from scripts.lan_load.harness import Install, Biller


def run(work: Path, pg_bin: Path):
    work=work.resolve()
    if work.exists() and any(work.iterdir()):raise RuntimeError('Use a new empty scratch directory')
    work.mkdir(parents=True,exist_ok=True)
    inst=Install(work/'home',str(pg_bin.resolve()))
    report={'physical_printer':False,'live_pharmacy':False,'checks':[]}
    biller=None
    def check(name,ok,details=None):
        report['checks'].append({'name':name,'ok':bool(ok),'details':details})
        print(name+': '+('PASS' if ok else 'FAIL'),flush=True)
        if not ok:raise RuntimeError('Workflow gate failed: '+name)
    try:
        inst.start(180);cid=inst.seed();biller=Biller(inst);biller.login()
        status,branches=biller.get('/api/branches');check('branch_selection',status==200)
        branch=branches['default_branch_id'];biller.c.headers['X-Branch-Id']=str(branch)
        first=inst.new_product(cid,'QA medicine five percent',[('BASE',20,40)])
        second=inst.new_product(cid,'QA medicine twelve percent',[('BASE2',10,50)])
        connection=inst.manager().connect(autocommit=True)
        try:
            with connection.cursor() as cursor:
                cursor.execute('UPDATE products SET gst_percent=5 WHERE id=%s',(first,))
                cursor.execute('UPDATE products SET gst_percent=12 WHERE id=%s',(second,))
        finally:connection.close()
        day=(datetime.now(timezone.utc)+timedelta(minutes=330)).date().isoformat()
        expiry=(datetime.now(timezone.utc)+timedelta(days=180)).date().isoformat()
        status,body=biller.post('/api/purchases',{'product_id':first,'quantity':10,'purchase_cost':5,'batch_no':'RESTOCK','expiry_date':expiry,'supplier_invoice_no':'QA-RESTOCK-001'})
        check('purchase_entry',status==200,{'status':status})
        payload={'items':[{'product_id':first,'quantity':3},{'product_id':second,'quantity':1}],'gst_by_item':True,'discount_type':'amount','discount_value':4,'payment_mode':'Cash','customer_name':'QA sample customer'}
        status,body=biller.post('/api/sales',payload)
        check('mixed_gst_cash_sale',status==200,{'status':status})
        cash_id=body['sale_id'];status,detail=biller.get(f'/api/sales/{cash_id}')
        check('mixed_gst_amounts',status==200 and round(detail['sale']['grand_total'],2)==38.43,{'grand_total':detail['sale']['grand_total']})
        pdf=biller.c.get(f'/api/invoice-templates/pdf/{cash_id}')
        decoded=[]
        for stream in re.findall(rb'stream\r?\n(.*?)endstream',pdf.content,re.S):
            try:decoded.append(zlib.decompress(base64.a85decode(stream.strip(),adobe=True)))
            except Exception:decoded.append(stream)
        check('invoice_pdf_total',pdf.status_code==200 and pdf.content.startswith(b'%PDF') and b'38.43' in b' '.join(decoded))
        (work/'sample-invoice.pdf').write_bytes(pdf.content)
        due_payload={'items':[{'product_id':first,'quantity':2}],'gst_by_item':True,'is_due':True,'customer_name':'QA due customer','payment_mode':'Due'}
        status,due=biller.post('/api/sales',due_payload);check('due_sale',status==200)
        due_id=due['sale_id']
        for amount,mode in [(7,'Cash'),(14,'UPI')]:
            status,_=biller.post(f'/api/sales/{due_id}/payments',{'amount':amount,'mode':mode})
            check('payment_'+mode.lower(),status==200)
        status,paid=biller.get(f'/api/sales/{due_id}')
        check('payment_reconciliation',status==200 and paid['total_paid']==21 and paid['balance']==0,{'paid':paid['total_paid'],'balance':paid['balance']})
        line=next(item for item in detail['items'] if item['product_id']==first)
        status,credit=biller.post(f'/api/sales/{cash_id}/refund',{'items':[{'sale_item_id':line['id'],'quantity':1}],'reason':'QA return'})
        check('partial_return',status==200 and credit['refund_amount']==9.45,{'status':status,'amount':credit.get('refund_amount')})
        status,_=biller.post('/api/expenses',{'expense_date':day,'category':'Travel','amount':5,'payment_mode':'Cash','note':'QA fixture'})
        check('expense_entry',status==200)
        stocks=dict(inst.sql('SELECT id,stock_qty FROM products WHERE id IN (%s,%s)',(first,second)))
        check('stock_reconciliation',stocks=={first:26,second:9},stocks)
        closing_url=f'/api/reports/cash-closing?day={day}&tz_offset=-330'
        response=biller.c.put(closing_url,json={'opening':100,'counted':130.98,'cash_refunds':9.45},headers=biller._csrf())
        closing=response.json().get('closing',{})
        check('cash_closing',response.status_code==200 and closing.get('expected')==130.98 and closing.get('difference')==0,closing)
        service=BackupService(inst.manager())
        backup=service.create_backup('manual')
        check('backup_verification',service.verify_backup(backup.file)==[],{'bytes':backup.size_bytes,'revision':backup.alembic_revision})
        restored=service.restore_drill(backup.file)
        check('backup_restore_copy',restored.report.ok and restored.report.schema_checked,{'revision':restored.report.alembic_revision,'counts':restored.report.row_counts})
        report['ok']=True
        return report
    finally:
        if biller:biller.close()
        inst.cleanup();report['scratch_stopped']=not inst.manager().status().running
        (work/'report.json').write_text(json.dumps(report,indent=2,default=str)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',type=Path,required=True);parser.add_argument('--pg-bin',type=Path,required=True)
    args=parser.parse_args();result=run(args.work,args.pg_bin)
    raise SystemExit(0 if result['ok'] and result['scratch_stopped'] else 1)

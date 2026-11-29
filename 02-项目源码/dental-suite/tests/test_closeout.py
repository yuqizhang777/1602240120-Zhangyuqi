import json
import sqlite3
from datetime import datetime
import pytest
from suite.core import add, invoice_balance, sync_installments
from suite.finance import reverse_allocation


def receipt(h, invoice, amount, verify=True):
    item=h.cmd('frontdesk','payment.record',{'patient_id':1,'clinic_id':1,'invoice_id':invoice,'kind':'receipt','amount_cents':amount,'method':'现金','reference':f'CLOSE-{h.serial}'})['id']
    if verify:h.cmd('finance','payment.verify',{'id':item,'accept':True,'reason':'核对到账'})
    return item


def installment(h, invoice, amounts=(30000,50000)):
    aid=h.cmd('finance','installment.request',{'invoice_id':invoice,'items':[{'amount_cents':value,'due_date':day} for value,day in zip(amounts,['2026-11-20','2026-12-20'])],'consent':'患者同意分期','reason':'核对未收余额'})['id']
    h.cmd('operations','approval.decide',{'id':aid,'version':1,'accept':True,'note':'独立复核通过'})
    return aid


def test_reschedule_failure_preserves_original_and_success_links_both_directions(h):
    old=h.booking(pid=1);h.confirm(old)
    occupied=h.booking(pid=3,start='2026-11-08 09:45:00');h.confirm(occupied)
    old_row=h.one('appointment',old)
    payload={'id':old,'version':old_row['version'],'patient_id':1,'clinic_id':1,'doctor_id':1,'service_id':1,'starts':'2026-11-08 09:45:00','minutes':30,'room_id':1,'stage_id':None,'reason':'与患者核对改约','channel':'电话'}
    h.cmd('frontdesk','appointment.reschedule',payload,409)
    assert h.one('appointment',old)==old_row
    assert h.get('patient_lin',f'/mini/detail/appointment/{old}')['reschedule_links']==[]
    new=h.cmd('frontdesk','appointment.reschedule',{**payload,'starts':'2026-11-08 11:00:00'})['id']
    previous=h.get('patient_lin',f'/mini/detail/appointment/{old}')
    current=h.get('patient_lin',f'/mini/detail/appointment/{new}')
    assert previous['status']=='rescheduled' and previous['reschedule_links'][0]['id']==new
    assert current['status']=='confirmed' and current['reschedule_links'][0]['id']==old
    assert previous['reschedule_links'][0]['relation']=='next'
    assert current['reschedule_links'][0]['relation']=='previous'
    h.get('patient_chen',f'/mini/detail/appointment/{new}',404)


def test_public_invoice_explanation_has_separate_version_and_never_copies_internal_reason(h):
    visit,invoice=h.unpaid()
    secret='内部复核备注，不得面向患者公开'
    public='经核对本次诊疗项目，向您补充结算说明。'
    original=h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    h.cmd('frontdesk','invoice.issue',{'visit_id':visit,'reason':secret,'public_reason':public})
    mini=h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    assert mini['current_version']==original['current_version']+1
    assert mini['total_cents']==original['total_cents']
    assert mini['current']['public_reason']==public
    assert secret not in json.dumps(mini,ensure_ascii=False)
    web=h.get('patient_lin',f'/detail/invoice/{invoice}')
    assert secret not in json.dumps(web,ensure_ascii=False)
    assert h.get('frontdesk',f'/detail/invoice/{invoice}')['current']['reason']==secret
    h.cmd('frontdesk','invoice.issue',{'visit_id':visit,'reason':secret,'public_reason':public})
    assert h.get('patient_lin',f'/mini/detail/invoice/{invoice}')['current_version']==mini['current_version']
    h.cmd('patient_lin','invoice.issue',{'visit_id':visit,'public_reason':'自己修改'},403)


def test_installments_use_approval_baseline_pending_receipts_and_reversal(h):
    _,invoice=h.unpaid();receipt(h,invoice,20000)
    installment(h,invoice)
    part=lambda:h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    start=part();assert start['installment_summary']['basis_cents']==20000
    assert [x['covered_cents'] for x in start['installments']]==[0,0]
    pending=receipt(h,invoice,35000,verify=False)
    assert [x['covered_cents'] for x in part()['installments']]==[0,0]
    h.cmd('finance','payment.verify',{'id':pending,'accept':True,'reason':'实收已核验'})
    paid=part();assert [x['covered_cents'] for x in paid['installments']]==[30000,5000]
    assert [x['remaining_cents'] for x in paid['installments']]==[0,45000]
    assert paid['installments'][0]['progress_status']=='paid'
    assert h.get('finance',f'/detail/invoice/{invoice}')['installments'][1]['covered_cents']==5000
    # Exercise the shared reversal primitive used by financial commands.
    with h.db.connect(True) as c:
        reverse_allocation(c,h.db.config,{'id':5},pending,invoice,10000,'隔离测试：核验资金冲回')
        sync_installments(c,h.db.config)
    reversed=part();assert [x['covered_cents'] for x in reversed['installments']]==[25000,0]
    assert sum(x['remaining_cents'] for x in reversed['installments'])==reversed['due_cents']==55000
    h.db.config.fixed_now=datetime(2026,11,21,11,30)
    assert part()['installments'][0]['progress_status']=='overdue'
    h.get('patient_chen',f'/mini/detail/invoice/{invoice}',404)


def test_installment_reapproval_resets_basis_and_fee_change_archives_plan(h):
    _,invoice=h.unpaid();receipt(h,invoice,20000);installment(h,invoice)
    receipt(h,invoice,30000);installment(h,invoice,(20000,30000))
    mini=h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    assert mini['installment_summary']['basis_cents']==50000
    assert [x['covered_cents'] for x in mini['installments']]==[0,0]
    line=mini['current']['lines'][0]
    approval=h.cmd('frontdesk','fee.request',{'invoice_id':invoice,'version':mini['version'],'items':[{'treatment_id':line['id'],'unit_cents':90000}],'reason':'内部计价复核'})['id']
    h.cmd('finance','approval.decide',{'id':approval,'version':1,'accept':True,'note':'独立复核'})
    changed=h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    assert changed['installments']==[] and changed['installment_summary']['status']=='needs_replan'
    assert changed['due_cents']==40000
    assert '内部计价复核' not in json.dumps(changed,ensure_ascii=False)
    assert changed['current']['public_reason']


def test_missing_installment_baseline_is_not_guessed(h):
    _,invoice=h.unpaid();approval=installment(h,invoice,(40000,60000))
    h.sql('DELETE FROM installment_basis WHERE approval_id=?',(approval,))
    data=h.get('patient_lin',f'/mini/detail/invoice/{invoice}')
    assert data['installment_summary']['status']=='needs_replan' and not data['installments']


def case(h,pid=1,who='patient_lin'):
    return h.cmd(who,'complaint.create',{'patient_id':pid,'clinic_id':1,'category':'服务','content':'请核对并答复就诊安排'})['id']


def resolve(h,item,text='门诊已核实并答复。',status='closed'):
    h.cmd('operations','complaint.resolve',{'id':item,'version':h.one('complaint',item)['version'],'status':status,'result':text})


def unread(h,item,who='patient_lin',pid=1):
    return [x for x in h.get(who,f'/mini/home?patient_id={pid}')['reminders'] if x['type']=='complaint' and x['id']==item and x['status']=='reply_unread']


def test_closed_service_reply_can_be_read_without_closing_other_business_and_new_reply_reappears(h):
    item=case(h);resolve(h,item)
    assert unread(h,item)
    before=h.one('complaint',item)
    data=h.get('patient_lin',f'/mini/detail/complaint/{item}')
    assert data['reply_unread']
    payload={'patient_id':1,'id':item,'version':before['version']}
    h.cmd('patient_lin','patient.notice_read',payload,key='read-reply-once')
    h.cmd('patient_lin','patient.notice_read',payload,key='read-reply-once')
    assert not unread(h,item) and h.one('complaint',item)==before
    resolve(h,item,'门诊补充了新的处理说明。',status='review')
    assert unread(h,item)
    h.cmd('patient_lin','patient.notice_read',payload,409)
    assert unread(h,item)
    latest=h.one('complaint',item)
    h.cmd('patient_lin','patient.notice_read',{**payload,'version':latest['version']})
    assert not unread(h,item) and h.one('complaint',item)==latest
    assert h.get('patient_lin',f'/mini/detail/complaint/{item}')['reply_unread'] is False


def test_reply_receipts_are_per_account_patient_version_and_require_csrf(h):
    item=case(h,2,'patient_chen');resolve(h,item)
    payload={'patient_id':2,'id':item,'version':h.one('complaint',item)['version']}
    h.cmd('patient_lin','patient.notice_read',payload,404)
    h.cmd('frontdesk','patient.notice_read',payload,403)
    with h.db.connect(True) as c:
        gid=add(c,'guardian',account_id=11,patient_id=2,relationship='监护人',proof='测试证明',expires_on='2026-11-20',approved_by=2)
    assert unread(h,item,pid=2) and unread(h,item,'patient_chen',2)
    h.cmd('patient_lin','patient.notice_read',payload)
    assert not unread(h,item,pid=2) and unread(h,item,'patient_chen',2)
    client=h.as_user('patient_chen')
    response=client.post('/api/commands/patient.notice_read',json={'key':'receipt-bad-csrf','data':payload},headers={'X-CSRF-Token':'bad'})
    assert response.status_code==403
    h.sql('UPDATE guardian SET active=0 WHERE id=?',(gid,))
    h.cmd('patient_lin','patient.notice_read',payload,404)
    empty=case(h)
    h.cmd('patient_lin','patient.notice_read',{'patient_id':1,'id':empty,'version':1},409)


def test_additive_upgrade_preserves_legacy_facts_and_append_only_trigger(h):
    with h.db.connect(True) as c:
        c.execute('DROP TABLE patient_read_receipt')
        c.execute('ALTER TABLE invoice_version DROP COLUMN public_reason')
        before=[dict(r) for r in c.execute('SELECT * FROM invoice_version ORDER BY id')]
        patients=[dict(r) for r in c.execute('SELECT * FROM patient ORDER BY id')]
    h.db.initialize();h.db.initialize()
    with h.db.connect() as c:
        after=[{k:v for k,v in dict(r).items() if k!='public_reason'} for r in c.execute('SELECT * FROM invoice_version ORDER BY id')]
        assert after==before and patients==[dict(r) for r in c.execute('SELECT * FROM patient ORDER BY id')]
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    with pytest.raises(sqlite3.IntegrityError):
        h.sql("UPDATE invoice_version SET public_reason='覆盖旧版本' WHERE id=1")
    old=h.get('patient_lin','/mini/detail/invoice/1')
    assert '未单独登记' in old['current']['public_reason']

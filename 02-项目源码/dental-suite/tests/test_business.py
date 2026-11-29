import json,sqlite3,threading,zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import pytest
from suite.core import add,one,rows,js,invoice_balance,payment_available,distribute,Error
from suite.maintenance import snapshot,restore_copy

def test_every_role_home_and_scope(h):
    for user in ['frontdesk','doctor_lin','doctor_xu','finance','operations','manager','nurse','followup','lab','patient_lin','patient_chen','admin']:
        h.get(user,'/bootstrap');h.get(user,'/dashboard')
    h.get('patient_lin','/detail/patient/2',404);h.get('lab','/detail/patient/1',403);h.get('admin','/detail/visit/1',403)
    h.get('front_south','/detail/visit/2',403)
    assert len(h.get('patient_lin','/data/patients')['items'])==1
    assert 'patient_id' not in h.get('lab','/detail/lab/1')

def test_csrf_revoked_sessions_and_idempotency(h):
    c=h.as_user('frontdesk');body={'key':'same-key-001','data':{'name':'独立测试','phone':'13800001000','clinic_id':1}}
    assert c.post('/api/commands/patient.save',json=body,headers={'X-CSRF-Token':'bad'}).status_code==403
    a=c.post('/api/commands/patient.save',json=body).json();b=c.post('/api/commands/patient.save',json=body).json();assert a['id']==b['id'] and b['replayed']
    body['data']['name']='changed';assert c.post('/api/commands/patient.save',json=body).status_code==409
    h.cmd('admin','account.enabled',{'id':2,'version':1,'enabled':False,'reason':'停用核验'})
    assert c.get('/api/dashboard').status_code==401

def test_global_booking_collision_and_atomic_reschedule(h):
    a=h.booking(pid=3);h.confirm(a)
    b=h.booking(pid=8);h.confirm(b,status=409)
    c=h.booking(pid=10,start='2026-11-08 09:30:00');h.confirm(c,status=409) # prepare padding
    d=h.booking(pid=12,start='2026-11-08 09:45:00');h.confirm(d)
    before=h.one('appointment',a)
    h.cmd('frontdesk','appointment.reschedule',{'id':a,'version':before['version'],'patient_id':3,'clinic_id':1,'doctor_id':1,'service_id':1,'starts':'2026-11-08 09:45:00','minutes':30,'room_id':1,'stage_id':None,'reason':'改约冲突','channel':'电话'},409)
    assert h.one('appointment',a)==before

def test_concurrent_confirm_serializes_resource_claims(h):
    a,b=h.booking(pid=3),h.booking(pid=8)
    c=h.as_user('frontdesk');cookie=c.cookies.get('suite_session');csrf=c.headers['X-CSRF-Token']
    from fastapi.testclient import TestClient
    barrier=threading.Barrier(2)
    def submit(aid):
        with TestClient(h.app) as x:
            x.cookies.set('suite_session',cookie);x.headers['X-CSRF-Token']=csrf;barrier.wait()
            return x.post('/api/commands/appointment.confirm',json={'key':f'concurrent-{aid}','data':{'id':aid,'version':1,'room_id':1}}).status_code
    with ThreadPoolExecutor(2) as ex:r=list(ex.map(submit,[a,b]))
    assert sorted(r)==[200,409]

def test_doctor_draft_confirmation_and_one_invoice(h):
    p=h.one('patient',5);h.cmd('doctor_lin','patient.allergies',{'patient_id':5,'version':p['version'],'items':[],'status':'verified_none','reason':'面询核实'})
    v=h.one('visit',4);h.cmd('doctor_lin','visit.start',{'id':4,'version':v['version'],'allergy_confirmed':True})
    v=h.one('visit',4);h.cmd('doctor_lin','visit.draft',{'id':4,'version':v['version'],'items':[{'service_id':6,'quantity_milli':500,'tooth':'全口'}],'note':'记录实际治疗','guidance':'按约复诊','additional_consent':'患者理解新增抛光项目并同意'})
    assert h.sql('SELECT COUNT(*) FROM invoice WHERE visit_id=4')[0][0]==0
    h.cmd('doctor_lin','visit.draft',{'id':4,'version':v['version'],'items':[],'note':'过期覆盖'},409)
    v=h.one('visit',4);h.cmd('doctor_lin','visit.confirm',{'id':4,'version':v['version'],'ended_at':'2026-11-07 11:30:00','followup_date':'2026-11-10'})
    first=h.one('visit',4)['confirmed_at'];a=h.cmd('frontdesk','invoice.issue',{'visit_id':4});b=h.cmd('frontdesk','invoice.issue',{'visit_id':4});assert a['id']==b['id']
    assert h.get('frontdesk',f'/detail/invoice/{a["id"]}')['total_cents']==4000
    assert h.one('visit',4)['confirmed_at']==first

def test_patient_private_followup_and_finance_hidden(h):
    t=h.sql("SELECT id,version FROM task WHERE patient_id=1 AND kind='followup'")[0]
    h.cmd('followup','task.contact',{'id':t[0],'version':t[1],'outcome':'contacted','note':'INTERNAL-SECRET','public':False})
    for path in [f'/detail/task/{t[0]}','/data/tasks','/dashboard']:
        assert 'INTERNAL-SECRET' not in json.dumps(h.get('patient_lin',path))
    h.get('finance',f'/detail/task/{t[0]}',404)
    assert 'INTERNAL-SECRET' not in json.dumps(h.get('operations',f'/detail/task/{t[0]}'))

def test_plan_old_version_reject_and_partial_carryover(h):
    h.cmd('frontdesk','appointment.result',{'id':5,'version':1,'result':'cancelled_patient','reason':'变更计划'})
    p=h.get('doctor_lin','/detail/plan/1')
    stage_data=[{'source_stage_id':s['id'],'title':s['title'],'due_date':s['due_date'],'items':[{'service_id':x['service_id'],'quantity_milli':2000 if s['position']==1 else x['quantity_milli'],'tooth':x['tooth']} for x in s['items']]} for s in p['stages']]
    h.cmd('doctor_lin','plan.revise',{'id':1,'version':p['version'],'title':p['title'],'goal':'增加一次检查','stages':stage_data,'reason':'患者选择变更'})
    new=h.get('patient_lin','/detail/plan/1');assert new['stages'][0]['status']=='planned';assert new['stages'][0]['items'][0]['performed_milli']==1000
    h.cmd('patient_lin','plan.decide',{'id':1,'version':new['version'],'plan_version_id':p['current']['id'],'decision':'accepted','method':'患者网页确认','reference':'错误旧版'},404)
    h.cmd('patient_lin','plan.decide',{'id':1,'version':new['version'],'plan_version_id':new['current']['id'],'decision':'accepted','method':'患者网页确认','reference':'接受新版本'})
    assert h.one('plan',1)['status']=='active'

def test_lab_receive_is_not_ready_and_rework_blocks(h):
    h.cmd('lab','lab.transition',{'id':1,'version':1,'action':'ship','note':'已发出'})
    h.cmd('nurse','lab.transition',{'id':1,'version':2,'action':'receive','note':'已收件'})
    a=h.booking(pid=2,did=2,rid=2,start='2026-11-09 09:00:00',sid=3,stage=5);h.confirm(a,2,409)
    h.cmd('doctor_xu','lab.transition',{'id':1,'version':3,'action':'approve','note':'验收通过'});h.confirm(a,2)
    h.cmd('doctor_xu','lab.transition',{'id':1,'version':4,'action':'rework','note':'重新核对后返工'})
    assert h.one('lab_order',1)['batch']==2
    assert h.sql("SELECT COUNT(*) FROM task WHERE kind='coordination' AND source_type='lab' AND source_id=1")[0][0]==1

def test_deposit_frozen_refund_prevents_double_spend(h):
    _,i=h.unpaid(amount=60000);h.cmd('frontdesk','payment.allocate',{'payment_id':4,'invoice_id':i,'amount_cents':60000,'consent':'本人确认'})
    assert next(p for p in h.get('finance','/data/payments')['items'] if p['id']==4)['available_cents']==40000
    r=h.cmd('frontdesk','refund.request',{'payment_id':4,'amount_cents':30000,'reason':'退未使用余额'})['id'];h.cmd('finance','refund.decide',{'id':r,'version':1,'accept':True,'reason':'原路核实'})
    _,j=h.unpaid(amount=20000)
    h.cmd('frontdesk','payment.allocate',{'payment_id':4,'invoice_id':j,'amount_cents':15000,'consent':'本人确认'},409)
    with h.db.connect() as c:assert payment_available(c,4)==10000

def test_reprice_paid_invoice_refund_once(h):
    _,i=h.unpaid();h.cmd('frontdesk','payment.allocate',{'payment_id':4,'invoice_id':i,'amount_cents':100000,'consent':'确认抵扣'})
    v=h.one('invoice',i)['visit_id'];a=h.cmd('frontdesk','discount.request',{'visit_id':v,'amount_cents':20000,'reason':'核准费用调整'})['id'];h.cmd('finance','approval.decide',{'id':a,'version':1,'accept':True,'note':'费用依据已核实'})
    b=h.get('frontdesk',f'/detail/invoice/{i}');assert b['total_cents']==80000 and b['overpaid_cents']==20000
    r=h.cmd('frontdesk','refund.request',{'payment_id':4,'invoice_id':i,'amount_cents':20000,'reason':'退多收'})['id'];h.cmd('finance','refund.decide',{'id':r,'version':1,'accept':True,'reason':'同意'})
    payload={'id':r,'version':2,'success':True,'reference':'REFUND-UNIQUE','reason':'实际流水核验'}
    h.cmd('finance','refund.execute',payload,key='refund-once');h.cmd('finance','refund.execute',payload,key='refund-once')
    b=h.get('patient_lin',f'/detail/invoice/{i}');assert b['allocated_cents']==80000 and b['due_cents']==b['overpaid_cents']==0
    with h.db.connect() as c:assert payment_available(c,4)==0
    assert h.sql('SELECT SUM(amount_cents) FROM allocation WHERE invoice_id=?',(i,))[0][0]==80000

def test_pending_money_and_duplicates(h):
    _,i=h.unpaid(amount=60000);p={'patient_id':1,'clinic_id':1,'invoice_id':i,'kind':'receipt','amount_cents':70000,'method':'微信','reference':'UNIQUE-RECEIPT','happened_at':'2026-11-07 11:00:00'}
    pay=h.cmd('frontdesk','payment.record',p)['id'];assert h.get('frontdesk',f'/detail/invoice/{i}')['due_cents']==60000
    h.cmd('frontdesk','payment.record',p,409);h.cmd('finance','payment.verify',{'id':pay,'accept':True,'reason':'核对'},400)
    h.cmd('finance','payment.verify',{'id':pay,'accept':True,'excess_consent':'患者同意转预收','reason':'已核验'})
    with h.db.connect() as c:assert payment_available(c,pay)==10000

def test_installment_sum_not_new_ar_and_selfapproval_forbidden(h):
    _,i=h.unpaid();a=h.cmd('finance','installment.request',{'invoice_id':i,'items':[{'amount_cents':40000,'due_date':'2026-11-20'},{'amount_cents':60000,'due_date':'2026-12-20'}],'consent':'已确认','reason':'安排分期'})['id']
    h.cmd('finance','approval.decide',{'id':a,'version':1,'accept':True,'note':'自己审批'},403);h.cmd('operations','approval.decide',{'id':a,'version':1,'accept':True,'note':'核准'})
    assert h.get('finance',f'/detail/invoice/{i}')['due_cents']==100000
    h.cmd('frontdesk','payment.allocate',{'payment_id':4,'invoice_id':i,'amount_cents':40000,'consent':'确认抵扣'})
    assert h.get('finance',f'/detail/invoice/{i}')['due_cents']==60000

def test_quarter_completeness_loss_offsets_and_frozen_history(h):
    h.db.config.fixed_now=datetime(2027,1,5,11)
    h.sql("UPDATE cost SET status='verified' WHERE status='pending'")
    h.sql("UPDATE cost SET amount_cents=30000 WHERE id=1")
    q='2026-10-01';r=h.get('finance','/reports/quarter?quarter='+q);assert r['missing'];h.cmd('finance','quarter.submit',{'quarter':q,'reason':'错误提前冻结'},409)
    for row in r['doctors']:h.cmd('finance','coverage.confirm',{'quarter':q,'clinic_id':row['clinic_id'],'doctor_id':row['doctor_id'],'income_checked':True,'supply_checked':True,'operating_checked':True,'notes':'核验完整'})
    h.cmd('finance','coverage.zero',{'quarter':q,'clinic_id':2,'reason':'本期无业务'})
    a=h.cmd('finance','quarter.submit',{'quarter':q,'reason':'已核对全部来源'})['id'];h.cmd('operations','quarter.approve',{'id':a,'accept':True,'reason':'独立复核'})
    original=h.one('period_snapshot',a)['report'];r=json.loads(original);assert r['totals']['net_cents']<0 and r['totals']['fund_cents']==0
    discount=h.cmd('frontdesk','discount.request',{'visit_id':1,'amount_cents':1000,'reason':'上季度费用核实'})['id'];h.cmd('finance','approval.decide',{'id':discount,'version':1,'accept':True,'note':'批准'})
    b=h.cmd('finance','quarter.submit',{'quarter':q,'reason':'重述原服务季度'})['id'];h.cmd('operations','quarter.approve',{'id':b,'accept':True,'reason':'核准重述'})
    assert h.one('period_snapshot',a)['report']==original and h.one('period_snapshot',a)['status']=='superseded'
    assert json.loads(h.one('period_snapshot',b)['report'])['totals']['income_cents']==r['totals']['income_cents']-1000

def test_exact_allocation_and_missing_hours_block(h):
    assert sum(distribute(10001,{1:7,2:3,3:3}).values())==10001
    with pytest.raises(Error):distribute(10,{1:0})
    k=h.cmd('finance','cost.record',{'clinic_id':1,'quarter':'2026-10-01','kind':'operating','mode':'detail','reference':'RENT-Q4','amount_cents':10001,'note':'租金','source_type':'manual'})['id'];h.cmd('operations','cost.verify',{'id':k,'version':1,'accept':True,'note':'合同核实'})
    h.cmd('finance','cost.allocate',{'id':k,'version':2},409)
    ss=h.sql("SELECT id,doctor_id FROM schedule WHERE starts='2026-11-05 09:00:00' AND clinic_id=1")
    for sid,did in ss:
        w=h.cmd('doctor_lin' if did==1 else 'doctor_xu','workhour.submit',{'schedule_id':sid,'starts':'2026-11-05 09:00:00','ends':'2026-11-05 12:00:00','break_minutes':0,'reason':'实际出诊'})['id'];h.cmd('manager','workhour.confirm',{'id':w,'version':1})
    result=h.cmd('finance','cost.allocate',{'id':k,'version':2});assert sum(result['shares'].values())==10001

def test_import_is_atomic_and_repeat_safe(h):
    row={'old_id':'OLD-001','name':'历史档案','phone':'13800009876','clinic_id':1,'birth_date':'1990-01-01'}
    b=h.cmd('admin','import.preview',{'source':'test-source','rows':[row]})['id'];h.cmd('operations','import.commit',{'id':b,'reason':'核对身份'})
    r=h.cmd('operations','import.commit',{'id':b,'reason':'重复执行'});assert r['already_imported'];assert h.sql("SELECT COUNT(*) FROM legacy_mapping WHERE source='test-source'")[0][0]==1
    bad=h.cmd('admin','import.preview',{'source':'bad-source','rows':[row,{**row,'old_id':'bad','clinic_id':99}]})['id'];h.cmd('operations','import.commit',{'id':bad,'reason':'错误批次'},400)
    assert h.sql("SELECT COUNT(*) FROM legacy_mapping WHERE source='bad-source'")[0][0]==0

def test_merge_preserves_balances_and_original_mapping(h):
    h.cmd('operations','patient.merge',{'source_id':1,'target_id':2,'reason':'双登录冲突','identity_reference':'核对'},409)
    before=h.sql('SELECT SUM(amount_cents) FROM payment WHERE patient_id=1')[0][0]
    h.cmd('operations','patient.merge',{'source_id':1,'target_id':3,'reason':'同一身份','identity_reference':'已核验'})
    assert h.one('patient',1)['merged_into']==3;assert h.one('account',11)['patient_id']==3
    assert h.sql('SELECT SUM(amount_cents) FROM payment WHERE patient_id=3')[0][0]==before
    assert h.get('patient_lin','/detail/patient/1')['id']==3

def test_backup_restores_files_and_refuses_corruption(h):
    info=snapshot(h.db);restored=restore_copy(h.db,info['name']);assert h.db.config.database.exists()
    with sqlite3.connect(restored['database']) as c:assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert c.execute('SELECT COUNT(*) FROM session').fetchone()[0]==0
    path=h.db.config.database.parent/'backups'/info['name'];path.write_bytes(b'broken')
    with pytest.raises((Error,zipfile.BadZipFile)):restore_copy(h.db,info['name'])

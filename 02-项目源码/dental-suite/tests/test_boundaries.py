import json,base64
from suite.core import add,one,rows,js,quarter

def test_every_authorized_collection(h):
    role_lists={'frontdesk':['patients','appointments','visits','plans','invoices','payments','refunds','tasks','complaints','schedules','services'],'doctor_lin':['patients','appointments','visits','plans','labs','tasks','schedules','workhours','approvals','materials'],'operations':['appointments','tasks','approvals','costs','doctors','qualifications','services','clinics','rooms','workhours','periods','imports','settings'],'finance':['patients','invoices','payments','refunds','tasks','costs','services','workhours','materials','periods','settings'],'admin':['accounts','imports','audit','settings'],'patient_lin':['patients','appointments','visits','plans','invoices','payments','refunds','tasks','complaints'],'lab':['labs']}
    for user,kinds in role_lists.items():
        for kind in kinds:assert 'items' in h.get(user,'/data/'+kind)
    h.get('manager','/reports/metrics?start=2026-11-01&end=2026-12-01');h.get('finance','/reports/daily?clinic_id=1&day=2026-11-07')

def test_nested_scope_and_attachment_access(h):
    assert h.get('front_south','/detail/patient/2')['visits']==[]
    h.get('finance','/detail/plan/1',403);h.get('operations','/detail/visit/1',403)
    raw=base64.b64encode(b'%PDF-1.4\nminimal-test').decode();c=h.as_user('doctor_lin')
    a=c.post('/api/attachments',json={'patient_id':1,'visit_id':1,'category':'临床资料','name':'private.pdf','content':raw});assert a.status_code==200,a.text
    aid=a.json()['id'];assert h.as_user('patient_lin').get('/api/attachments/'+str(aid)).status_code==404
    assert h.as_user('frontdesk').get('/api/attachments/'+str(aid)).status_code==403
    assert h.as_user('patient_chen').get('/api/attachments/'+str(aid)).status_code==404
    assert h.as_user('lab').get('/api/attachments/'+str(aid)).status_code==404
    assert h.as_user('followup').get('/api/attachments/'+str(aid)).status_code==403
    lab=h.as_user('lab').post('/api/attachments',json={'lab_id':1,'category':'加工资料','name':'lab.pdf','content':raw});assert lab.status_code==200,lab.text
    assert h.as_user('lab').get('/api/attachments/'+str(lab.json()['id'])).status_code==200

def test_material_return_invalidates_verified_cost(h):
    # New quarter avoids deliberately seeded aggregate cost coverage.
    q='2027-01-01';u=h.cmd('doctor_lin','material.use',{'lot_id':1,'visit_id':1,'doctor_id':1,'quantity_milli':1000,'reason':'实际领用'})['id']
    k=h.cmd('finance','cost.record',{'clinic_id':1,'doctor_id':1,'quarter':q,'kind':'supply','mode':'detail','reference':'USAGE-01','amount_cents':500,'note':'净领用','source_type':'material','source_id':u})['id']
    h.cmd('operations','cost.verify',{'id':k,'version':1,'accept':True,'note':'已核验'})
    h.cmd('doctor_lin','material.use',{'lot_id':1,'visit_id':1,'doctor_id':1,'quantity_milli':500,'return_use_id':u,'reason':'未使用退回'})
    assert h.one('cost',k)['amount_cents']==250 and h.one('cost',k)['status']=='pending'
    r=h.get('finance','/reports/quarter?quarter='+q);assert any('USAGE-01' in x for x in r['missing'])
    h.cmd('finance','cost.verify',{'id':k,'version':3,'accept':True,'note':'退回后净额已核验'})

def test_closed_clinic_still_in_required_quarter_scope(h):
    with h.db.connect(True) as c:
        add(c,'cost',clinic_id=3,doctor_id=3,quarter='2026-10-01',kind='supply',mode='summary',reference='CLOSED-COST',amount_cents=50000,status='verified',note='历史成本',actor_id=5,verified_by=6,at=h.db.config.stamp())
        c.execute('UPDATE clinic SET active=0 WHERE id=3');c.execute('UPDATE account SET clinic_ids=? WHERE id=5',(js([1,2]),))
    r=h.cmd('finance','quarter.submit',{'quarter':'2026-10-01','reason':'漏范围'},403);assert '所有有效门店' in r['detail']

def test_added_hour_participant_invalidates_allocation(h):
    with h.db.connect(True) as c:
        cost=add(c,'cost',clinic_id=1,quarter='2026-10-01',kind='operating',mode='detail',reference='OVERHEAD',amount_cents=30000,status='verified',note='公共费用',actor_id=5,verified_by=6,at=h.db.config.stamp())
        for did in [1,2]:
            sid=add(c,'schedule',doctor_id=did,clinic_id=1,starts='2026-10-01 09:00:00',ends='2026-10-01 10:00:00');add(c,'workhour',schedule_id=sid,starts='2026-10-01 09:00:00',ends='2026-10-01 10:00:00',minutes=60,status='confirmed',submitted_by=3,confirmed_by=7,reason='实际确认')
    h.cmd('finance','cost.allocate',{'id':cost,'version':1})
    with h.db.connect(True) as c:
        sid=add(c,'schedule',doctor_id=3,clinic_id=1,starts='2026-10-01 09:00:00',ends='2026-10-01 10:00:00');add(c,'workhour',schedule_id=sid,starts='2026-10-01 09:00:00',ends='2026-10-01 10:00:00',minutes=60,status='confirmed',submitted_by=14,confirmed_by=7,reason='补充实际确认')
    assert any('完整工时依据变化' in x for x in h.get('finance','/reports/quarter?quarter=2026-10-01')['missing'])
    shares=h.cmd('finance','cost.allocate',{'id':cost,'version':2})['shares'];assert list(shares.values())==[10000,10000,10000]

def test_correction_recalculates_descendant_stages(h):
    h.cmd('frontdesk','appointment.result',{'id':5,'version':1,'result':'cancelled_patient','reason':'修订方案'})
    p=h.get('doctor_lin','/detail/plan/1');stages=[{'source_stage_id':s['id'],'title':s['title'],'due_date':s['due_date'],'items':[{'service_id':x['service_id'],'quantity_milli':x['quantity_milli'],'tooth':x['tooth']} for x in s['items']]} for s in p['stages']]
    h.cmd('doctor_lin','plan.revise',{'id':1,'version':p['version'],'title':p['title'],'goal':'核对方案','stages':stages,'reason':'版本更新'})
    new=h.get('patient_lin','/detail/plan/1');h.cmd('patient_lin','plan.decide',{'id':1,'version':new['version'],'plan_version_id':new['current']['id'],'decision':'accepted','method':'患者网页确认','reference':'同意'})
    a=h.cmd('doctor_lin','visit.amend',{'id':1,'version':1,'items':[],'note':'纠正误录治疗','reason':'原项目未发生'})['id'];h.cmd('doctor_xu','approval.decide',{'id':a,'version':1,'accept':True,'note':'独立复核'})
    after=h.get('doctor_lin','/detail/plan/1');assert after['stages'][0]['status']=='planned'
    aid=h.booking(pid=1,start='2026-11-10 09:00:00',sid=3,stage=after['stages'][1]['id']);h.confirm(aid,1,409)

def test_transfer_future_only_and_cross_clinic_read(h):
    h.cmd('frontdesk','appointment.result',{'id':5,'version':1,'result':'cancelled_patient','reason':'转诊协调'})
    t=h.cmd('doctor_lin','transfer.request',{'stage_id':2,'to_doctor_id':3,'to_clinic_id':3,'summary':'只交接后续阶段'})['id'];h.cmd('doctor_zhou','transfer.decide',{'id':t,'accept':True,'response':'接替安排'})
    assert h.one('stage',2)['doctor_id']==3 and h.one('stage',2)['clinic_id']==3
    assert h.one('visit',1)['doctor_id']==1 and h.one('visit',1)['clinic_id']==1
    assert h.get('doctor_zhou','/detail/plan/1')['id']==1
    assert h.get('doctor_zhou','/data/plans')['total']==1

def test_approved_fee_correction_keeps_clinical_facts(h):
    _,i=h.unpaid();before=h.one('visit',h.one('invoice',i)['visit_id']);detail=h.get('frontdesk',f'/detail/invoice/{i}')
    a=h.cmd('frontdesk','fee.request',{'invoice_id':i,'version':detail['version'],'items':[{'treatment_id':detail['current']['lines'][0]['id'],'unit_cents':80000}],'reason':'已核实原价格误记'})['id'];h.cmd('finance','approval.decide',{'id':a,'version':1,'accept':True,'note':'费用依据复核'})
    assert h.get('finance',f'/detail/invoice/{i}')['total_cents']==80000
    assert h.one('visit',before['id'])==before;assert h.sql('SELECT unit_cents FROM treatment WHERE visit_id=?',(before['id'],))[0][0]==100000

def test_patient_complaint_routes_to_responsible_owner(h):
    result=h.cmd('patient_lin','complaint.create',{'patient_id':1,'clinic_id':1,'category':'服务','content':'希望确认下次就诊安排'})
    owner=h.one('account',h.one('complaint',result['id'])['owner_id'])
    assert set(json.loads(owner['roles'])) & {'clinic_admin','operations','manager'}
    assert 1 in json.loads(owner['clinic_ids'])

def test_account_scope_approval_revokes_old_session(h):
    old=h.as_user('frontdesk');a=h.cmd('admin','account.scope',{'id':2,'version':1,'roles':['front'],'clinic_ids':[2],'reason':'调岗'})['id']
    h.cmd('operations','approval.decide',{'id':a,'version':1,'accept':True,'note':'门店范围核准'})
    assert old.get('/api/dashboard').status_code==401;assert json.loads(h.one('account',2)['clinic_ids'])==[2]

def test_account_reenable_requires_approval(h):
    h.cmd('admin','account.enabled',{'id':2,'version':1,'enabled':False,'reason':'离岗'})
    a=h.cmd('admin','account.enabled',{'id':2,'version':2,'enabled':True,'reason':'重新到岗'});assert not h.one('account',2)['enabled']
    h.cmd('operations','approval.decide',{'id':a['approval_id'],'version':1,'accept':True,'note':'重新核准'})
    assert h.one('account',2)['enabled']

def test_alternative_plans_cannot_both_be_accepted(h):
    data={'patient_id':1,'clinic_id':1,'title':'备选治疗','goal':'选择方案','alternative_group':'同一牙位备选','stages':[{'title':'检查','due_date':'2026-11-10','items':[{'service_id':1,'quantity_milli':1000,'tooth':'全口'}]}]}
    a=h.cmd('doctor_lin','plan.publish',data);b=h.cmd('doctor_lin','plan.publish',data)
    h.cmd('patient_lin','plan.decide',{'id':a['id'],'version':1,'plan_version_id':a['plan_version_id'],'decision':'accepted','method':'患者网页确认','reference':'选择A'})
    h.cmd('patient_lin','plan.decide',{'id':b['id'],'version':1,'plan_version_id':b['plan_version_id'],'decision':'accepted','method':'患者网页确认','reference':'不能同时选择B'},409)

def test_discount_reversal_unblocks_full_clinical_correction(h):
    a=h.cmd('frontdesk','discount.request',{'visit_id':1,'amount_cents':1000,'reason':'原减免'})['id'];h.cmd('finance','approval.decide',{'id':a,'version':1,'accept':True,'note':'核准'})
    discount=h.get('frontdesk','/detail/invoice/1')['discounts'][0]
    reverse=h.cmd('frontdesk','discount.reverse_request',{'discount_id':discount['id'],'reason':'整次治疗误录，先核实冲回减免'})['id'];h.cmd('finance','approval.decide',{'id':reverse,'version':1,'accept':True,'note':'独立复核'})
    amendment=h.cmd('doctor_lin','visit.amend',{'id':1,'version':1,'items':[],'note':'核实本次无实际治疗','reason':'纠正误录'})['id'];h.cmd('doctor_xu','approval.decide',{'id':amendment,'version':1,'accept':True,'note':'临床核实'})
    h.cmd('frontdesk','invoice.issue',{'visit_id':1});i=h.get('frontdesk','/detail/invoice/1');assert i['total_cents']==0 and i['overpaid_cents']==8000 and i['discounts'][0]['reversed_at']

def test_new_clinic_can_be_managed_by_creator(h):
    cid=h.cmd('operations','clinic.save',{'name':'新增演示门诊','address':'演示地址','manager':'负责人','phone':'02012345678','area':100,'active':True})['id']
    assert cid in h.get('operations','/bootstrap')['user']['clinic_ids']
    assert cid in [x['id'] for x in h.get('admin','/bootstrap')['clinics']]
    h.cmd('operations','room.save',{'clinic_id':cid,'name':'新诊室','active':True,'reason':'新门店初始化'})

def test_extra_treatment_requires_consent_and_extension_checks_resources(h):
    h.cmd('doctor_lin','patient.allergies',{'patient_id':5,'version':1,'items':[],'status':'verified_none','reason':'核对'})
    h.cmd('doctor_lin','visit.start',{'id':4,'version':2,'allergy_confirmed':True})
    data={'id':4,'version':3,'items':[{'service_id':6,'quantity_milli':500,'tooth':'全口'}],'note':'诊中新增抛光'}
    h.cmd('doctor_lin','visit.draft',data,400)
    h.cmd('doctor_lin','visit.draft',{**data,'additional_consent':'已向患者说明新增项目和费用并取得同意'})
    h.cmd('doctor_lin','visit.extend',{'id':4,'version':4,'expected_ends':'2026-11-07 11:45:00','consent':'同意延长','reason':'增加治疗需要时间'})
    assert h.one('appointment',4)['ends']=='2026-11-07 11:45:00'
    h.cmd('doctor_lin','visit.extend',{'id':4,'version':5,'expected_ends':'2026-11-07 14:15:00','consent':'同意','reason':'超出排班且冲突'},409)

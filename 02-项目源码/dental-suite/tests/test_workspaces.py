import json
from fastapi.testclient import TestClient
from suite.core import add,js,password_hash,DEFAULT_PASSWORD,has_role
from suite.migrations import upgrade_workspaces


def test_main_catalog_and_integrated_admin(h):
    catalog=TestClient(h.app).get('/api/demo-accounts').json()
    assert [a['username'] for a in catalog['accounts'] if a['primary']]==['admin','doctor_lin','frontdesk','finance','patient_lin']
    assert sum(not a['primary'] for a in catalog['accounts'])==9
    boot=h.get('admin','/bootstrap')
    assert boot['user']['roles']==['clinic_admin'] and boot['maintenance_access']
    assert set(boot['primary_roles'])=={'clinic_admin','front','doctor','finance','patient'}
    for kind in ['clinics','rooms','accounts','tasks','periods','services','workhours','materials']:
        assert 'items' in h.get('admin','/data/'+kind)
    h.get('admin','/backups')
    h.get('admin','/data/visits',403);h.get('admin','/detail/plan/1',403)
    request=h.cmd('admin','price.request',{'service_id':1,'clinic_id':1,'cents':10000,'effective_from':'2026-11-09','reason':'独立复核测试'})
    h.cmd('admin','approval.decide',{'id':request['id'],'version':1,'accept':True,'note':'本人不得复核'},403)
    assert not has_role({'role':'front','roles':['front','clinic_admin']},'admin')


def restricted_admin(h,clinics):
    with h.db.connect(True) as c:
        return add(c,'account',username='branch_admin',display_name='分店管理',password_hash=password_hash(DEFAULT_PASSWORD),roles=js(['clinic_admin']),clinic_ids=js(clinics))


def test_branch_admin_cannot_take_over_other_accounts_or_backups(h):
    restricted_admin(h,[2])
    visible=h.get('branch_admin','/data/accounts')['items']
    assert 'front_south' in [a['username'] for a in visible]
    assert 'operations' not in [a['username'] for a in visible]
    h.cmd('branch_admin','account.reset',{'id':6,'password':'DifferentStrong2026!','reason':'越店'},403)
    h.cmd('branch_admin','account.enabled',{'id':4,'version':1,'enabled':False,'reason':'越店'},403)
    h.cmd('branch_admin','account.scope',{'id':13,'version':1,'roles':['front'],'clinic_ids':[1,2],'reason':'超范围'},403)
    h.cmd('branch_admin','account.create',{'username':'bad_global_admin','display_name':'非法运维授权','password':'DifferentStrong2026!','roles':['admin'],'clinic_ids':[2],'reason':'不能继承运维'},403)
    for url in ['/backups','/backups/suite-20261107-000000-12345678.zip','/data/audit','/data/imports']:
        h.get('branch_admin',url,403)
    assert h.as_user('branch_admin').post('/api/backups').status_code==403
    assert h.as_user('branch_admin').post('/api/backups/suite-20261107-000000-12345678.zip/restore-copy').status_code==403
    assert h.one('account',4)['enabled']==1


def test_all_clinics_do_not_implicitly_grant_sensitive_maintenance(h):
    restricted_admin(h,[1,2,3])
    assert not h.get('branch_admin','/bootstrap')['maintenance_access']
    h.get('branch_admin','/backups',403)
    h.cmd('branch_admin','account.reset',{'id':6,'password':'DifferentStrong2026!','reason':'重置独立复核人'},403)
    h.cmd('branch_admin','import.preview',{'source':'legacy','rows':[]},403)


def test_patient_workspace_role_scope_and_patient_filter(h):
    admin=h.get('admin','/patients/1/workspace')
    assert not {'visits','plans','payments'} & {x['key'] for x in admin['sections']}
    h.get('admin','/patients/1/workspace?section=visits',403)
    h.get('patient_lin','/patients/2/workspace',404)
    h.sql('INSERT OR IGNORE INTO patient_clinic VALUES(1,2)')
    south=h.get('front_south','/patients/1/workspace?section=appointments')
    assert south['data']['total']==0
    assert h.get('frontdesk','/patients/1/workspace?section=appointments')['data']['total']>0
    assert all(x['clinic_id']==2 and x['patient_id']==1 for x in south['data']['items'])
    for kind in ['appointments','visits','plans','invoices','payments','refunds','tasks','labs','complaints']:
        rows=h.get('frontdesk',f'/patients/1/workspace?section={kind}')['data']['items']
        assert all(x['patient_id']==1 and x['clinic_id'] in [1,2] for x in rows)
    h.get('finance','/patients/1/workspace?section=plans',403)


def test_doctor_patient_charges_do_not_expose_other_doctors_or_payments(h):
    mine,_=h.unpaid(pid=1,did=1,amount=12300)
    other,_=h.unpaid(pid=1,did=2,amount=98700)
    data=h.get('doctor_lin','/patients/1/workspace?section=charges')['data']
    assert mine in [x['id'] for x in data['items']] and other not in [x['id'] for x in data['items']]
    assert not {'allocated_cents','due_cents','reference','payment_id'} & set(data['items'][0])
    h.get('doctor_lin','/patients/1/workspace?section=payments',403)


def test_reception_followup_and_private_notification(h):
    task=h.cmd('frontdesk','task.create',{'patient_id':1,'clinic_id':1,'doctor_id':1,'kind':'followup','title':'术后联系','due_date':'2026-11-08'})['id']
    assert h.one('task',task)['owner_id']==2
    secret='内部随访病情测试内容'
    h.cmd('doctor_lin','task.notify',{'id':task,'channel':'电话','result':'已送达','note':secret})
    for who in ['admin','operations','manager']:
        detail=h.get(who,f'/detail/task/{task}')
        assert secret not in json.dumps(detail,ensure_ascii=False)
        assert detail['notifications'][0]['result']=='已送达'
    assert h.get('doctor_lin',f'/detail/task/{task}')['notifications'][0]['note']==secret
    h.cmd('frontdesk','task.contact',{'id':task,'version':1,'outcome':'needs_doctor','note':'请医生确认','public':False})
    h.cmd('frontdesk','task.contact',{'id':task,'version':2,'outcome':'resolve','note':'不得代替医生','public':False},403)


def test_reception_lab_report_requires_evidence_and_doctor_acceptance(h):
    order=h.one('lab_order',1)
    data={'id':1,'version':order['version'],'action':'ship','note':'合作机构通知发货','source_reference':'电话记录 2026-11-07 / 运单 DEMO-01'}
    h.cmd('frontdesk','lab.report',{**data,'action':'approve'},400)
    h.cmd('frontdesk','lab.report',{**data,'source_reference':''},400)
    h.cmd('front_south','lab.report',data,403)
    h.cmd('frontdesk','lab.report',data)
    event=h.get('frontdesk','/detail/lab/1')['events'][-1]
    assert event['source']=='staff_report' and event['source_reference']==data['source_reference'] and event['actor_id']==2
    h.cmd('frontdesk','lab.transition',{'id':1,'version':order['version']+1,'action':'receive','note':'不得代验收'},403)
    h.cmd('doctor_lin','lab.transition',{'id':1,'version':order['version']+1,'action':'receive','note':'非负责医生不能接替验收'},403)
    h.cmd('doctor_xu','lab.transition',{'id':1,'version':order['version']+1,'action':'receive','note':'门诊实物已收'})
    h.cmd('doctor_xu','lab.transition',{'id':1,'version':order['version']+2,'action':'approve','note':'质量已核验'})
    assert h.one('lab_order',1)['status']=='ready'


def test_workspace_upgrade_is_idempotent_and_preserves_data(h):
    with h.db.connect(True) as c:
        tables=['patient','visit','treatment','invoice','payment','allocation','plan','stage','task','lab_order']
        before={t:[tuple(r) for r in c.execute('SELECT * FROM '+t+' ORDER BY id')] for t in tables}
        a=dict(c.execute("SELECT * FROM account WHERE username='admin'").fetchone())
        c.execute("DELETE FROM meta WHERE key='workspaces_v2'")
        c.execute("UPDATE account SET roles='[\"admin\"]',version=1 WHERE username='admin'")
        upgrade_workspaces(c,h.db.config);upgrade_workspaces(c,h.db.config)
        b=dict(c.execute("SELECT * FROM account WHERE username='admin'").fetchone())
        assert b['roles']=='["clinic_admin"]' and b['version']==2
        assert all(b[k]==a[k] for k in ['id','username','password_hash','clinic_ids'])
        assert before=={t:[tuple(r) for r in c.execute('SELECT * FROM '+t+' ORDER BY id')] for t in tables}
        c.execute("DELETE FROM meta WHERE key='workspaces_v2'")
        c.execute("UPDATE account SET roles='[\"admin\",\"front\"]' WHERE username='admin'")
        upgrade_workspaces(c,h.db.config)
        assert json.loads(c.execute("SELECT roles FROM account WHERE username='admin'").fetchone()[0])==['admin','front']

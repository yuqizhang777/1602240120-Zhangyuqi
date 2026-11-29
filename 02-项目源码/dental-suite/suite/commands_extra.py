from .core import *
from .commands_care import appointment_access

@command('visit.extend','doctor','id,version,expected_ends,consent,reason')
def extend_visit(c,u,d,cfg):
    v=visit_access(c,u,d.i('id'),cfg,True);version(v,d.i('version'))
    if v['status']!='active' or not v['appointment_id']:raise Error('仅正在接诊的安排可延长预计占用。',409)
    a=one(c,'SELECT * FROM appointment WHERE id=?',(v['appointment_id'],));end=d.ts('expected_ends')
    if end<=a['ends'] or end<=cfg.stamp() or (datetime.fromisoformat(end)-datetime.fromisoformat(a['starts'])).total_seconds()>8*3600:raise Error('预计结束须在当前时间和原结束之后，总占用不超过8小时。')
    occupied=check_slot(c,cfg,a['doctor_id'],a['patient_id'],a['clinic_id'],a['room_id'],a['service_id'],a['starts'],end,a['id'])
    c.execute('UPDATE appointment SET ends=?,occupied_until=?,version=version+1 WHERE id=?',(end,occupied,a['id']));c.execute('UPDATE visit SET version=version+1 WHERE id=?',(v['id'],))
    reason=d.s('reason');consent=d.s('consent');add(c,'visit_event',visit_id=v['id'],action='expected_extension',reason=reason,consent=consent,actor_id=u['id'],at=cfg.stamp());add(c,'appointment_event',appointment_id=a['id'],action='extended',reason=reason,detail=js({'old_ends':a['ends'],'new_ends':end}),actor_id=u['id'],at=cfg.stamp());return {'id':v['id']}

@command('discount.reverse_request','front,finance','discount_id,reason')
def reverse_discount(c,u,d,cfg):
    x=one(c,'SELECT * FROM discount WHERE id=?',(d.i('discount_id'),));v=visit_access(c,u,x['visit_id'],cfg)
    if c.execute('SELECT 1 FROM discount_reversal WHERE discount_id=?',(x['id'],)).fetchone():raise Error('该项减免已冲回。',409)
    return {'id':add(c,'approval',kind='discount_reverse',target_id=v['id'],clinic_id=v['clinic_id'],patient_id=v['patient_id'],reason=d.s('reason'),payload=js({'discount_id':x['id'],'amount_cents':x['amount_cents']}),requested_by=u['id'],at=cfg.stamp())}

@command('fee.request','front,finance','invoice_id,version,items,reason')
def fee_request(c,u,d,cfg):
    i=invoice_access(c,u,d.i('invoice_id'),cfg);version(i,d.i('version'));v=one(c,'SELECT * FROM visit WHERE id=?',(i['visit_id'],))
    original=rows(c,'SELECT * FROM treatment WHERE visit_id=? AND revision=?',(v['id'],v['revision']));incoming=d.arr('items',minimum=1,maximum=30)
    prices={}
    for item in incoming:
        x=Data(item);tid=x.i('treatment_id')
        if tid in prices:raise Error('一条治疗行不能重复更正。')
        prices[tid]=x.i('unit_cents',minimum=0,maximum=10000000)
    if set(prices)!={x['id'] for x in original}:raise Error('计价更正须逐项对应当前已确认治疗，不可改变治疗数量或增加项目。')
    lines=[{**x,'unit_cents':prices[x['id']],'total_cents':line_amount(x['quantity_milli'],prices[x['id']])} for x in original]
    return {'id':add(c,'approval',kind='fee',target_id=v['id'],clinic_id=v['clinic_id'],patient_id=v['patient_id'],reason=d.s('reason'),payload=js({'invoice_id':i['id'],'invoice_version':i['version'],'visit_version':v['version'],'clinical_revision':v['revision'],'lines':lines}),requested_by=u['id'],at=cfg.stamp())}

@command('account.scope','admin','id,version,roles,clinic_ids,reason')
def account_scope(c,u,d,cfg):
    a=one(c,'SELECT * FROM account WHERE id=?',(d.i('id'),));version(a,d.i('version'));roles=d.arr('roles',minimum=1,maximum=5);clinics=d.arr('clinic_ids',maximum=100)
    if a['patient_id'] or a['lab_id']:raise Error('患者/加工机构身份不改为内部岗位，请建立独立人员账号。')
    if any(not isinstance(r,str) or r not in ROLES or r in ['patient','lab'] for r in roles) or any(type(x)!=int for x in clinics):raise Error('岗位或门店格式不正确。')
    need_account_scope(c,u,a);need_account_assignment(c,u,roles,clinics)
    if a['maintenance_access']:need_maintenance(c,u)
    if 'doctor' in roles and not a['doctor_id']:raise Error('医生岗位须绑定医生身份，请先建立对应独立医生账号。')
    for cid in clinics:one(c,'SELECT id FROM clinic WHERE id=?',(cid,))
    if is_admin_role(json.loads(a['roles'])) and not is_admin_role(roles) and other_admin_count(c,a['id'])==0:raise Error('必须保留至少一名有效管理员。',409)
    payload={'account_version':a['version'],'roles':roles,'clinic_ids':clinics}
    return {'id':add(c,'approval',kind='account_scope',target_id=a['id'],reason=d.s('reason'),payload=js(payload),requested_by=u['id'],at=cfg.stamp())}

@command('access.revoke','operations','id,guardian,reason')
def access_revoke(c,u,d,cfg):
    table='guardian' if d.b('guardian') else 'access_grant';x=one(c,'SELECT * FROM '+table+' WHERE id=?',(d.i('id'),));patient_access(c,u,x['patient_id'],cfg)
    c.execute('UPDATE '+table+' SET active=0 WHERE id=?',(x['id'],));return {'id':x['id'],'reason':d.s('reason')}

@command('appointment.correct','front','id,version,arrived,arrived_at,reason,evidence')
def correct_arrival(c,u,d,cfg):
    a=appointment_access(c,u,d.i('id'),cfg);version(a,d.i('version'));arrived=d.b('arrived');reason=d.s('reason');evidence=d.s('evidence')
    v=one(c,'SELECT * FROM visit WHERE appointment_id=?',(a['id'],),False)
    if arrived:
        if a['status']!='missed' or v:raise Error('仅误记爽约且尚无就诊记录的安排可补记到诊。',409)
        at=d.ts('arrived_at')
        if at[:10]!=a['starts'][:10] or at>cfg.stamp():raise Error('补记到诊须为预约日实际发生时间。')
        if a['room_id']:check_slot(c,cfg,a['doctor_id'],a['patient_id'],a['clinic_id'],a['room_id'],a['service_id'],a['starts'],a['ends'],a['id'])
        vid=add(c,'visit',appointment_id=a['id'],patient_id=a['patient_id'],doctor_id=a['doctor_id'],clinic_id=a['clinic_id'],stage_id=a['stage_id'],arrived_at=at)
        c.execute("UPDATE appointment SET status='arrived',arrived=1,arrived_at=?,version=version+1 WHERE id=?",(at,a['id']))
    else:
        if a['status']!='arrived' or not v or v['status']!='waiting' or v['started_at'] or c.execute('SELECT 1 FROM draft WHERE visit_id=?',(v['id'],)).fetchone():raise Error('已经接诊的事实不能通过签到纠错挪用，请交由负责医生核实并走临床更正。',409)
        c.execute("UPDATE visit SET status='stopped',version=version+1 WHERE id=?",(v['id'],));c.execute("UPDATE appointment SET status='cancelled_clinic',arrived=0,arrived_at=NULL,version=version+1 WHERE id=?",(a['id'],));vid=v['id']
    add(c,'appointment_event',appointment_id=a['id'],action='arrival_correction',reason=reason,detail=js({'before':{'status':a['status'],'arrived':a['arrived'],'arrived_at':a['arrived_at']},'evidence':evidence,'arrived':arrived}),actor_id=u['id'],at=cfg.stamp())
    return {'id':a['id'],'visit_id':vid}

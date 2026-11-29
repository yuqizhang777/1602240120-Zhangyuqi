from .core import *

@command('patient.save','front','id,version,name,birth_date,phone,address,email,emergency_name,emergency_phone,clinic_id')
def patient_save(c,u,d,cfg):
    cid=d.i('clinic_id');clinic_scope(u,cid)
    birth=d.date('birth_date') if d.d.get('birth_date') else None
    if birth and (birth>cfg.today() or birth<'1900-01-01'):raise Error('出生日期不合理。')
    fields=dict(name=d.s('name',maximum=80),birth_date=birth,phone=d.s('phone',minimum=6,maximum=30),address=d.s('address','',minimum=0,maximum=300),email=d.s('email','',minimum=0,maximum=100),emergency_name=d.s('emergency_name','',minimum=0,maximum=80),emergency_phone=d.s('emergency_phone','',minimum=0,maximum=30))
    if fields['email'] and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',fields['email']):raise Error('邮箱格式不正确。')
    if d.d.get('id'):
        p=patient_access(c,u,d.i('id'),cfg);version(p,d.i('version'));pid=p['id']
        audit(c,u,'patient.before','patient',pid,p,cfg.stamp());c.execute('UPDATE patient SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',[*fields.values(),pid])
    else:pid=add(c,'patient',number='P-'+secrets.token_hex(4).upper(),created_at=cfg.stamp(),**fields)
    c.execute('INSERT OR IGNORE INTO patient_clinic VALUES(?,?)',(pid,cid));return {'id':pid}

@command('patient.allergies','front,doctor','patient_id,version,items,status,reason')
def allergies(c,u,d,cfg):
    p=patient_access(c,u,d.i('patient_id'),cfg);version(p,d.i('version'));items=d.arr('items',maximum=20)
    if any(not isinstance(x,str) or not 1<=len(x.strip())<=80 for x in items):raise Error('过敏项请逐项填写，不超过80字。')
    state=d.choice('status',['unknown','reported_none','reported','verified_none','verified'])
    if state.startswith('verified'):need(u,'doctor')
    if (state in ['reported','verified'])!=bool(items):raise Error('过敏条目与核实状态不一致。')
    c.execute('UPDATE allergy SET active=0 WHERE patient_id=?',(p['id'],))
    for name in sorted(set(x.strip() for x in items)):add(c,'allergy',patient_id=p['id'],name=name,noted_at=cfg.stamp(),actor_id=u['id'])
    verified=state.startswith('verified');c.execute('UPDATE patient SET allergy_status=?,allergy_verified_at=?,allergy_verified_by=?,version=version+1 WHERE id=?',(state,cfg.stamp() if verified else None,u['id'] if verified else None,p['id']))
    c.execute("UPDATE visit SET allergy_checked=0,version=version+1 WHERE patient_id=? AND status IN('waiting','active')",(p['id'],));return {'id':p['id'],'reason':d.s('reason')}

@command('patient.merge','operations','source_id,target_id,reason,identity_reference')
def patient_merge(c,u,d,cfg):
    src=patient_access(c,u,d.i('source_id'),cfg);dst=patient_access(c,u,d.i('target_id'),cfg)
    if src['id']==dst['id']:raise Error('不能合并同一份档案。')
    d.s('identity_reference');reason=d.s('reason')
    if c.execute('SELECT COUNT(*) FROM account WHERE patient_id IN(?,?)',(src['id'],dst['id'])).fetchone()[0]>1:raise Error('两份档案均绑定登录账号，请先核实处理账号归属。',409)
    ap=rows(c,"SELECT * FROM appointment WHERE patient_id IN(?,?) AND status IN('confirmed','arrived')",(src['id'],dst['id']))
    for a in ap:
        for b in ap:
            if a['patient_id']!=b['patient_id'] and a['starts']<b['ends'] and b['starts']<a['ends']:raise Error('两份档案存在重叠有效预约，先协调后再归并。',409)
    for table in ['account','guardian','access_grant','allergy','plan','appointment','visit','lab_order','payment','task','complaint','attachment','legacy_mapping']:
        c.execute(f'UPDATE {table} SET patient_id=? WHERE patient_id=?',(dst['id'],src['id']))
    c.execute('INSERT OR IGNORE INTO patient_clinic SELECT ?,clinic_id FROM patient_clinic WHERE patient_id=?',(dst['id'],src['id']))
    c.execute('UPDATE patient SET merged_into=?,version=version+1 WHERE id=?',(dst['id'],src['id']))
    c.execute("UPDATE patient SET allergy_status='unknown',allergy_verified_at=NULL,version=version+1 WHERE id=?",(dst['id'],));c.execute("UPDATE visit SET allergy_checked=0,version=version+1 WHERE patient_id=? AND status IN('waiting','active')",(dst['id'],))
    return {'id':dst['id'],'old_patient_id':src['id'],'old_number':src['number'],'reason':reason}

@command('access.grant','operations','account_id,patient_id,expires_on,purpose,guardian,relationship,proof')
def access_grant(c,u,d,cfg):
    a=one(c,'SELECT * FROM account WHERE id=?',(d.i('account_id'),));pid=d.i('patient_id');patient_access(c,u,pid,cfg)
    if a['id']==u['id']:raise Error('不能批准本人的临时调阅授权。')
    expires=d.date('expires_on')
    if expires<cfg.today():raise Error('授权到期日期不能早于今天。')
    if d.b('guardian'):
        if 'patient' not in json.loads(a['roles']):raise Error('监护绑定仅用于患者入口账号。')
        gid=add(c,'guardian',account_id=a['id'],patient_id=pid,relationship=d.s('relationship'),proof=d.s('proof'),expires_on=expires,approved_by=u['id'])
    else:
        if 'doctor' not in json.loads(a['roles']):raise Error('临床临时调阅授权仅授予医生岗位。')
        gid=add(c,'access_grant',account_id=a['id'],patient_id=pid,purpose=d.s('purpose'),expires_on=expires,approved_by=u['id'])
    return {'id':gid,'guardian':d.b('guardian')}

@command('doctor.save','operations','id,version,code,name,title,birth_date,address,phone,email,expertise,active')
def doctor_save(c,u,d,cfg):
    fields=dict(code=d.s('code',maximum=40),name=d.s('name',maximum=80),title=d.s('title','',minimum=0,maximum=100),birth_date=d.date('birth_date') if d.d.get('birth_date') else None,address=d.s('address','',minimum=0),phone=d.s('phone','',minimum=0,maximum=30),email=d.s('email','',minimum=0,maximum=100),expertise=d.s('expertise','',minimum=0),active=int(d.b('active',True)))
    if d.d.get('id'):
        old=one(c,'SELECT * FROM doctor WHERE id=?',(d.i('id'),));version(old,d.i('version'));did=old['id'];c.execute('UPDATE doctor SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',[*fields.values(),did])
        if not fields['active']:
            for a in rows(c,"SELECT * FROM appointment WHERE doctor_id=? AND starts>? AND status='confirmed'",(did,cfg.stamp())):task(c,cfg,'coordination','医生停诊，请协调预约','appointment',a['id'],a['patient_id'],a['clinic_id'],did)
    else:did=add(c,'doctor',**fields)
    return {'id':did}

@command('qualification.save','operations','id,version,doctor_id,category,proof,valid_from,valid_until,status,reason')
def qualification_save(c,u,d,cfg):
    did=d.i('doctor_id');one(c,'SELECT id FROM doctor WHERE id=?',(did,));start=d.date('valid_from');end=d.date('valid_until') if d.d.get('valid_until') else None
    if end and end<start:raise Error('证照有效区间不正确。')
    state=d.choice('status',['pending','approved','rejected','revoked']);proof=d.s('proof','',minimum=0)
    if state=='approved' and not proof:raise Error('核验通过须填写证明依据。')
    fields=dict(doctor_id=did,category=d.s('category'),proof=proof,valid_from=start,valid_until=end,status=state,reviewed_by=u['id'],reason=d.s('reason'))
    if d.d.get('id'):
        old=one(c,'SELECT * FROM qualification WHERE id=?',(d.i('id'),));version(old,d.i('version'));qid=old['id'];c.execute('UPDATE qualification SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',[*fields.values(),qid])
    else:qid=add(c,'qualification',**fields)
    for a in rows(c,"SELECT * FROM appointment WHERE doctor_id=? AND starts>? AND status='confirmed'",(did,cfg.stamp())):
        try:clinician_ok(c,did,a['service_id'],a['starts'])
        except Error:task(c,cfg,'coordination','专业资质变化，请核对安排','appointment',a['id'],a['patient_id'],a['clinic_id'],did)
    return {'id':qid}

@command('service.save','operations','id,version,code,name,category,unit,quantity_step,minutes,needs_tooth,qualification,active')
def service_save(c,u,d,cfg):
    minutes=d.i('minutes',minimum=5,maximum=240)
    if minutes%5:raise Error('参考时长以5分钟为单位。')
    fields=dict(code=d.s('code',maximum=40),name=d.s('name',maximum=100),category=d.s('category'),unit=d.s('unit',maximum=20),quantity_step=d.i('quantity_step',1000,maximum=1000),minutes=minutes,needs_tooth=int(d.b('needs_tooth')),qualification=d.s('qualification','',minimum=0),active=int(d.b('active',True)))
    if d.d.get('id'):
        s=one(c,'SELECT * FROM service WHERE id=?',(d.i('id'),));version(s,d.i('version'));sid=s['id'];c.execute('UPDATE service SET '+','.join(k+'=?' for k in fields)+',version=version+1 WHERE id=?',[*fields.values(),sid])
    else:sid=add(c,'service',**fields)
    return {'id':sid}

@command('price.request','finance,operations','service_id,clinic_id,cents,effective_from,reason')
def price_request(c,u,d,cfg):
    sid=d.i('service_id');one(c,'SELECT id FROM service WHERE id=?',(sid,));cid=d.i('clinic_id');clinic_scope(u,cid)
    start=d.date('effective_from')
    if start<cfg.today():raise Error('新价格只能从今天或未来生效。')
    payload={'service_id':sid,'clinic_id':cid,'cents':d.i('cents',minimum=0,maximum=10000000),'effective_from':start}
    return {'id':add(c,'approval',kind='price',target_id=sid,clinic_id=cid,reason=d.s('reason'),payload=js(payload),requested_by=u['id'],at=cfg.stamp())}

@command('clinic.save','operations','id,name,address,manager,phone,email,area,active')
def clinic_save(c,u,d,cfg):
    fields=dict(name=d.s('name',maximum=80),address=d.s('address'),manager=d.s('manager'),phone=d.s('phone',maximum=30),email=d.s('email','',minimum=0),area=d.i('area',minimum=1,maximum=100000),active=int(d.b('active',True)))
    if d.d.get('id'):
        cid=d.i('id');clinic_scope(u,cid)
        if not fields['active'] and c.execute("SELECT 1 FROM appointment WHERE clinic_id=? AND starts>? AND status IN('confirmed','arrived')",(cid,cfg.stamp())).fetchone():raise Error('请先协调该门店仍有效的预约。',409)
        c.execute('UPDATE clinic SET '+','.join(k+'=?' for k in fields)+' WHERE id=?',[*fields.values(),cid])
    else:
        prior_clinics={r[0] for r in c.execute('SELECT id FROM clinic')}
        cid=add(c,'clinic',**fields)
        # The creator administers this newly created resource; no existing clinic is granted.
        c.execute('UPDATE account SET clinic_ids=?,version=version+1 WHERE id=?',(js(sorted(set(u['clinic_ids']+[cid]))),u['id']))
        for a in rows(c,'SELECT id,clinic_ids FROM account WHERE maintenance_access=1 AND id<>?',(u['id'],)):
            scope=set(json.loads(a['clinic_ids']))
            if prior_clinics<=scope:c.execute('UPDATE account SET clinic_ids=?,version=version+1 WHERE id=?',(js(sorted(scope|{cid})),a['id']))
    return {'id':cid}

@command('room.save','manager,operations','id,clinic_id,name,active,reason')
def room_save(c,u,d,cfg):
    cid=d.i('clinic_id');clinic_scope(u,cid);name=d.s('name');active=d.b('active',True)
    if d.d.get('id'):
        r=one(c,'SELECT * FROM room WHERE id=? AND clinic_id=?',(d.i('id'),cid));rid=r['id'];c.execute('UPDATE room SET name=?,active=? WHERE id=?',(name,int(active),rid))
        if not active:
            for a in rows(c,"SELECT * FROM appointment WHERE room_id=? AND starts>? AND status='confirmed'",(rid,cfg.stamp())):task(c,cfg,'coordination','诊室停用，请协调：'+d.s('reason'),'appointment',a['id'],a['patient_id'],cid,a['doctor_id'])
    else:rid=add(c,'room',clinic_id=cid,name=name,active=int(active))
    return {'id':rid}

@command('schedule.create','manager,operations','doctor_id,clinic_id,starts,ends,kind,reason')
def schedule_create(c,u,d,cfg):
    did=d.i('doctor_id');cid=d.i('clinic_id');clinic_scope(u,cid);one(c,'SELECT id FROM doctor WHERE id=? AND active=1',(did,));start=d.ts('starts');end=d.ts('ends');kind=d.choice('kind',['work','leave'],'work')
    if end<=start or (datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()>16*3600:raise Error('单次出诊应为不超过16小时的有效时间段。')
    if kind=='work':
        for x in rows(c,'SELECT * FROM schedule WHERE doctor_id=? AND active=1',(did,)):
            if x['starts']<end and x['ends']>start:raise Error('医生已有重叠出诊或请假。',409)
            if x['kind']=='work' and x['clinic_id']!=cid:
                gap=(datetime.fromisoformat(start)-datetime.fromisoformat(x['ends'])).total_seconds()/60 if x['ends']<=start else (datetime.fromisoformat(x['starts'])-datetime.fromisoformat(end)).total_seconds()/60
                if gap<setting(c,'travel_minutes',30,cfg):raise Error('出诊安排未满足跨店缓冲。',409)
    sid=add(c,'schedule',doctor_id=did,clinic_id=cid,starts=start,ends=end,kind=kind)
    if kind=='leave':
        for a in rows(c,"SELECT * FROM appointment WHERE doctor_id=? AND starts<? AND ends>? AND status='confirmed'",(did,end,start)):task(c,cfg,'coordination','医生请假，待改约：'+d.s('reason'),'appointment',a['id'],a['patient_id'],a['clinic_id'],did)
    return {'id':sid}

@command('schedule.disable','manager,operations','id,version,reason')
def schedule_disable(c,u,d,cfg):
    s=one(c,'SELECT * FROM schedule WHERE id=?',(d.i('id'),));clinic_scope(u,s['clinic_id']);version(s,d.i('version'))
    affected=rows(c,"SELECT * FROM appointment WHERE doctor_id=? AND clinic_id=? AND starts>=? AND ends<=? AND status IN('confirmed','arrived')",(s['doctor_id'],s['clinic_id'],s['starts'],s['ends']))
    if affected:raise Error('该排班还有有效预约，请先逐项协调改约或取消。',409)
    c.execute('UPDATE schedule SET active=0,version=version+1 WHERE id=?',(s['id'],));return {'id':s['id'],'reason':d.s('reason')}

@command('workhour.submit','doctor,manager','schedule_id,starts,ends,break_minutes,reason')
def workhour_submit(c,u,d,cfg):
    s=one(c,"SELECT * FROM schedule WHERE id=? AND kind='work'",(d.i('schedule_id'),));clinic_scope(u,s['clinic_id'])
    if u['role']=='doctor' and s['doctor_id']!=u['doctor_id']:raise Error('只能提交本人的实际出诊。',403)
    start=d.ts('starts');end=d.ts('ends');pause=d.i('break_minutes',0,minimum=0,maximum=480);minutes=int((datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds()/60)-pause
    if minutes<0 or minutes>960 or end<start or end>cfg.stamp():raise Error('实际出诊时间不合法，不能填写未来事实。无实际出诊可登记相同起止时间并说明原因。')
    if c.execute('SELECT 1 FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.doctor_id=? AND w.schedule_id<>? AND w.starts<? AND w.ends>?',(s['doctor_id'],s['id'],end,start)).fetchone():raise Error('实际出诊与另一已记录工时重叠。',409)
    old=one(c,'SELECT * FROM workhour WHERE schedule_id=?',(s['id'],),False)
    if old:
        audit(c,u,'workhour.before','workhour',old['id'],old,cfg.stamp());c.execute("UPDATE workhour SET starts=?,ends=?,break_minutes=?,minutes=?,status='pending',submitted_by=?,confirmed_by=NULL,reason=?,version=version+1 WHERE id=?",(start,end,pause,minutes,u['id'],d.s('reason'),old['id']));wid=old['id']
    else:wid=add(c,'workhour',schedule_id=s['id'],starts=start,ends=end,break_minutes=pause,minutes=minutes,submitted_by=u['id'],reason=d.s('reason'))
    return {'id':wid}

@command('workhour.confirm','manager,operations','id,version')
def workhour_confirm(c,u,d,cfg):
    w=one(c,'SELECT w.*,s.clinic_id FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE w.id=?',(d.i('id'),));clinic_scope(u,w['clinic_id']);version(w,d.i('version'))
    if w['submitted_by']==u['id']:raise Error('实际工时须由另一授权人员核实。',403)
    c.execute("UPDATE workhour SET status='confirmed',confirmed_by=?,version=version+1 WHERE id=?",(u['id'],w['id']));return {'id':w['id']}

@command('account.create','admin','username,display_name,password,roles,clinic_ids,doctor_id,patient_id,lab_id,reason')
def account_create(c,u,d,cfg):
    name=d.s('username',maximum=40)
    if not re.fullmatch(r'[A-Za-z0-9_.-]{3,40}',name):raise Error('账号名为3—40位字母、数字或下划线。')
    roles=d.arr('roles',minimum=1,maximum=5);clinics=d.arr('clinic_ids',maximum=100)
    if any(not isinstance(r,str) or r not in ROLES for r in roles) or any(type(x)!=int for x in clinics):raise Error('岗位或门店设置不正确。')
    need_account_assignment(c,u,roles,clinics)
    if 'patient' in roles and len(roles)!=1 or 'lab' in roles and len(roles)!=1:raise Error('患者和加工机构不能兼任内部岗位。')
    for cid in clinics:one(c,'SELECT id FROM clinic WHERE id=?',(cid,))
    did=d.d.get('doctor_id') or None;pid=d.d.get('patient_id') or None;lid=d.d.get('lab_id') or None
    if ('doctor' in roles)!=(did is not None) or ('lab' in roles)!=(lid is not None):raise Error('岗位与医生/加工机构绑定不一致。')
    if pid is not None and roles!=['patient']:raise Error('患者绑定仅用于患者账号。')
    if did:one(c,'SELECT id FROM doctor WHERE id=? AND active=1',(did,))
    if pid:canonical(c,pid)
    if lid:one(c,'SELECT id FROM lab_partner WHERE id=? AND active=1',(lid,))
    need_account_scope(c,u,{'roles':roles,'clinic_ids':clinics,'patient_id':pid,'lab_id':lid})
    uid=add(c,'account',username=name,display_name=d.s('display_name',maximum=80),password_hash=password_hash(d.s('password',minimum=12,maximum=150)),roles=js(roles),clinic_ids=js(clinics),doctor_id=did,patient_id=pid,lab_id=lid,enabled=0,must_change=1)
    ap=add(c,'approval',kind='account',target_id=uid,reason=d.s('reason'),payload=js({'roles':roles,'clinic_ids':clinics,'account_version':1}),requested_by=u['id'],at=cfg.stamp());return {'id':uid,'approval_id':ap}

@command('account.enabled','admin','id,version,enabled,reason')
def account_enabled(c,u,d,cfg):
    a=one(c,'SELECT * FROM account WHERE id=?',(d.i('id'),));version(a,d.i('version'));enable=d.b('enabled')
    need_account_scope(c,u,a)
    if a['maintenance_access']:need_maintenance(c,u)
    if a['id']==u['id']:raise Error('不能从此入口改变本人启用状态。')
    if enable:
        if c.execute("SELECT 1 FROM approval WHERE kind='account' AND target_id=? AND status='pending'",(a['id'],)).fetchone():raise Error('请先完成业务授权审批。')
        if cfg.secure and password_matches(DEFAULT_PASSWORD,a['password_hash']):raise Error('请先重置默认演示密码再启用。')
        if a['enabled']:raise Error('账号已经启用。')
        ap=add(c,'approval',kind='account',target_id=a['id'],reason=d.s('reason'),payload=js({'roles':json.loads(a['roles']),'clinic_ids':json.loads(a['clinic_ids']),'account_version':a['version']}),requested_by=u['id'],at=cfg.stamp())
        return {'id':a['id'],'approval_id':ap}
    if is_admin_role(json.loads(a['roles'])) and other_admin_count(c,a['id'])==0:raise Error('必须保留至少一名有效管理员。',409)
    c.execute('UPDATE account SET enabled=?,version=version+1 WHERE id=?',(int(enable),a['id']));c.execute('DELETE FROM session WHERE account_id=?',(a['id'],));return {'id':a['id'],'reason':d.s('reason')}

@command('account.reset','admin','id,password,reason')
def account_reset(c,u,d,cfg):
    aid=d.i('id');a=one(c,'SELECT * FROM account WHERE id=?',(aid,))
    need_account_scope(c,u,a);need_maintenance(c,u)
    if aid==u['id']:raise Error('本人请使用修改密码功能。')
    password=d.s('password',minimum=12,maximum=150)
    if password_matches(password,a['password_hash']):raise Error('新临时密码不能与当前密码相同。')
    c.execute('UPDATE account SET password_hash=?,must_change=1,version=version+1 WHERE id=?',(password_hash(password),aid));c.execute('DELETE FROM session WHERE account_id=?',(aid,));return {'id':aid,'reason':d.s('reason')}

@command('setting.request','operations,finance','key,value,effective_from,reason')
def setting_request(c,u,d,cfg):
    key=d.choice('key',['travel_minutes','prepare_minutes','missed_grace','quote_days','refund_note','backup_hours']);value=d.d.get('value')
    if key=='refund_note':
        if not isinstance(value,str) or len(value)>1000:raise Error('退款说明长度不正确。')
    elif type(value)!=int or value<1 or value>168:raise Error('参数应为1—168之间的整数。')
    start=d.date('effective_from')
    if start<cfg.today():raise Error('参数不能倒签生效。')
    return {'id':add(c,'approval',kind='setting',reason=d.s('reason'),payload=js({'key':key,'value':value,'effective_from':start}),requested_by=u['id'],at=cfg.stamp())}

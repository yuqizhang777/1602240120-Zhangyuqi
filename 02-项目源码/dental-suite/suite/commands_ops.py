from .core import *
from .finance import invoice_balance,issue_invoice,quarter_report

@command('approval.decide','operations,manager,finance,doctor','id,version,accept,note')
def approve(c,u,d,cfg):
    a=one(c,'SELECT * FROM approval WHERE id=?',(d.i('id'),));version(a,d.i('version'))
    if a['status']!='pending':raise Error('此事项已处理。',409)
    if a['requested_by']==u['id']:raise Error('申请人不能审批自己的申请。',403)
    if a['clinic_id']:clinic_scope(u,a['clinic_id'])
    kind=a['kind'];p=json.loads(a['payload']);accept=d.b('accept');note=d.s('note')
    if kind in ['account','account_scope']:
        need_account_scope(c,u,one(c,'SELECT * FROM account WHERE id=?',(a['target_id'],)))
        if not set(p['clinic_ids'])<=set(u['clinic_ids']):raise Error('申请范围超出本人授权。',403)
    if kind=='clinical':
        need(u,'doctor','operations')
        if not u['doctor_id'] or 'doctor' not in u['roles']:raise Error('临床更正必须由有医生身份的专业复核人员审核。',403)
    elif kind=='discount':
        need(u,'manager','finance','operations')
        if u['role']=='manager' and (p['amount_cents']>20000 or p['amount_cents']*10>p['gross_cents']):raise Error('该减免超过门店审批额度，请由总部财务审批。',403)
    elif kind in ['price','installment','fee','discount_reverse']:need(u,'finance','operations')
    else:need(u,'operations')
    if accept:
        if kind=='discount_reverse':
            if c.execute('SELECT 1 FROM discount_reversal WHERE discount_id=?',(p['discount_id'],)).fetchone():raise Error('减免已经冲回。',409)
            add(c,'discount_reversal',discount_id=p['discount_id'],approval_id=a['id'],at=cfg.stamp());issue_invoice(c,cfg,u,a['target_id'],'批准减免冲回：'+a['reason'])
        elif kind=='fee':
            v=one(c,'SELECT * FROM visit WHERE id=?',(a['target_id'],));version(v,p['visit_version']);i=one(c,'SELECT * FROM invoice WHERE id=?',(p['invoice_id'],));version(i,p['invoice_version'])
            add(c,'fee_revision',visit_id=v['id'],clinical_revision=p['clinical_revision'],lines=js(p['lines']),approval_id=a['id'],at=cfg.stamp());issue_invoice(c,cfg,u,v['id'],'批准计价更正：'+a['reason'])
        elif kind=='account_scope':
            account=one(c,'SELECT * FROM account WHERE id=?',(a['target_id'],));version(account,p['account_version'])
            if account['id']==u['id']:raise Error('不能审批本人账号的岗位范围。',403)
            if not set(p['clinic_ids'])<=set(u['clinic_ids']):raise Error('申请范围超出本人授权。',403)
            if is_admin_role(json.loads(account['roles'])) and not is_admin_role(p['roles']) and other_admin_count(c,account['id'])==0:raise Error('必须保留至少一名有效管理员。',409)
            c.execute('UPDATE account SET roles=?,clinic_ids=?,version=version+1 WHERE id=?',(js(p['roles']),js(p['clinic_ids']),account['id']));c.execute('DELETE FROM session WHERE account_id=?',(account['id'],))
        elif kind=='clinical':
            v=one(c,'SELECT * FROM visit WHERE id=?',(a['target_id'],));version(v,p['visit_version']);revision=v['revision']+1
            gross=sum(x['total_cents'] for x in p['lines']);discount=effective_discount(c,v['id'])
            if discount>gross:raise Error('原减免超过更正后金额，请先核实减免安排。',409)
            for line in p['lines']:add(c,'treatment',visit_id=v['id'],revision=revision,at=v['ended_at'],**line)
            add(c,'clinical_revision',visit_id=v['id'],number=revision,note=p['note'],guidance=p['guidance'],reason=a['reason'],actor_id=a['requested_by'],approved_by=u['id'],at=cfg.stamp())
            c.execute('UPDATE visit SET note=?,guidance=?,revision=?,version=version+1 WHERE id=?',(p['note'],p['guidance'],revision,v['id']))
            task(c,cfg,'billing','诊疗更正后请重新核对结算','visit',v['id'],v['patient_id'],v['clinic_id'],v['doctor_id'],v['stage_id'],v['id'])
            c.execute("UPDATE task SET status='open',closed_at=NULL,version=version+1 WHERE source_type='visit' AND source_id=? AND kind='billing'",(v['id'],))
            if v['stage_id']:
                from .commands_care import completed_items,stage_complete
                s=one(c,'SELECT * FROM stage WHERE id=?',(v['stage_id'],));required={}
                for x in rows(c,'SELECT * FROM planned_item WHERE stage_id=?',(s['id'],)):required[(x['service_id'],x['tooth'])]=required.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
                done=completed_items(c,s['id'])
                if any(done.get(k,0)<q for k,q in required.items()):
                    c.execute("UPDATE stage SET status='planned',completed_at=NULL,version=version+1 WHERE id=?",(s['id'],));c.execute("UPDATE plan SET status=CASE WHEN status='completed' THEN 'active' ELSE status END,version=version+1 WHERE id=?",(s['plan_id'],));task(c,cfg,'clinical_review','临床更正影响疗程，请复核后续安排','clinical_revision',revision*1000000+v['id'],v['patient_id'],v['clinic_id'],v['doctor_id'],s['id'])
                else:stage_complete(c,cfg,s['id'])
                from .commands_care import reconcile_stage_lineage
                reconcile_stage_lineage(c,cfg,v['stage_id'])
        elif kind=='discount':
            v=one(c,'SELECT * FROM visit WHERE id=?',(a['target_id'],))
            if v['revision']!=p['revision']:raise Error('临床版本已变化，请重新申请减免。',409)
            gross=c.execute('SELECT COALESCE(SUM(total_cents),0) FROM treatment WHERE visit_id=? AND revision=?',(v['id'],v['revision'])).fetchone()[0]
            already=effective_discount(c,v['id'])
            if p['amount_cents']>gross-already:raise Error('金额变化后已无足够可减免金额。',409)
            add(c,'discount',visit_id=v['id'],amount_cents=p['amount_cents'],approval_id=a['id'],at=cfg.stamp())
            if c.execute('SELECT 1 FROM invoice WHERE visit_id=?',(v['id'],)).fetchone():issue_invoice(c,cfg,u,v['id'],'批准费用减免：'+a['reason'])
        elif kind=='price':
            start=p['effective_from'];future=one(c,'SELECT id FROM price WHERE service_id=? AND clinic_id=? AND effective_from>=?',(p['service_id'],p['clinic_id'],start),False)
            if future:raise Error('此生效区间已有价格版本，请核对后重新申请。',409)
            c.execute('UPDATE price SET effective_until=? WHERE service_id=? AND clinic_id=? AND effective_from<? AND (effective_until IS NULL OR effective_until>?)',(start,p['service_id'],p['clinic_id'],start,start))
            add(c,'price',service_id=p['service_id'],clinic_id=p['clinic_id'],cents=p['cents'],effective_from=start,approved_by=u['id'],created_by=a['requested_by'])
        elif kind=='account':
            if not set(p['clinic_ids'])<=set(u['clinic_ids']):raise Error('不能批准超出本人门店范围的授权。',403)
            if a['target_id']==u['id']:raise Error('不能审批本人账号启用。',403)
            account=one(c,'SELECT * FROM account WHERE id=?',(a['target_id'],))
            if 'account_version' in p:version(account,p['account_version'])
            c.execute('UPDATE account SET enabled=1,version=version+1 WHERE id=?',(a['target_id'],))
        elif kind=='installment':
            b=invoice_balance(c,a['target_id'])
            if b['due_cents']!=p['due_cents']:raise Error('未收余额已变化，请重新安排分期。',409)
            for old in rows(c,'SELECT id FROM installment WHERE invoice_id=? AND active=1',(a['target_id'],)):close_tasks(c,cfg,'installment',old['id'],result='新分期版本替代')
            c.execute('UPDATE installment SET active=0 WHERE invoice_id=?',(a['target_id'],))
            add(c,'installment_basis',approval_id=a['id'],allocated_cents=b['allocated_cents'])
            close_tasks(c,cfg,'invoice',a['target_id'],'arrears','分期安排已重新核准')
            for n,x in enumerate(p['items'],1):
                part=add(c,'installment',invoice_id=a['target_id'],number=n,amount_cents=x['amount_cents'],due_date=x['due_date'],approval_id=a['id'])
                task(c,cfg,'arrears',f'第{n}期收款跟进','installment',part,a['patient_id'],a['clinic_id'],due_date=x['due_date'])
        elif kind=='setting':
            if p['key']=='travel_minutes':
                sched=rows(c,"SELECT * FROM schedule WHERE kind='work' AND active=1 AND starts>=? ORDER BY doctor_id,starts",(p['effective_from'],))
                for x,y in zip(sched,sched[1:]):
                    if x['doctor_id']==y['doctor_id'] and x['clinic_id']!=y['clinic_id'] and (datetime.fromisoformat(y['starts'])-datetime.fromisoformat(x['ends'])).total_seconds()/60<p['value']:raise Error('新跨店缓冲与现有出诊冲突，请先协调。',409)
            if p['key']=='prepare_minutes':
                ap=rows(c,"SELECT * FROM appointment WHERE status IN('confirmed','arrived') AND starts>=? ORDER BY starts",(p['effective_from'],))
                for x in ap:
                    for y in ap:
                        if x['id']!=y['id'] and (x['doctor_id']==y['doctor_id'] or x['room_id']==y['room_id']) and x['starts']<y['starts'] and datetime.fromisoformat(x['ends'])+timedelta(minutes=p['value'])>datetime.fromisoformat(y['starts']):raise Error('新准备时间与已有预约冲突，请先协调。',409)
            n=c.execute('SELECT COALESCE(MAX(version),0)+1 FROM setting WHERE key=?',(p['key'],)).fetchone()[0]
            add(c,'setting',key=p['key'],value=js(p['value']),version=n,effective_from=p['effective_from'],created_by=a['requested_by'],approved_by=u['id'])
    c.execute('UPDATE approval SET status=?,decided_by=?,decision_note=?,decided_at=?,version=version+1 WHERE id=?',('approved' if accept else 'rejected',u['id'],note,cfg.stamp(),a['id']));return {'id':a['id'],'kind':kind}


def task_access(c,u,tid,cfg):
    t=one(c,'SELECT * FROM task WHERE id=?',(tid,))
    if u['role']=='finance' and t['kind'] not in ['billing','balance_review','arrears']:raise Error('无权访问此任务。',404)
    if u['role']=='patient':
        if t['kind'] not in ['recall','followup'] or not t['patient_id']:raise Error('任务不对患者开放。',404)
        patient_access(c,u,t['patient_id'],cfg)
    elif u['role']=='doctor':
        if t['doctor_id']!=u['doctor_id'] and t['owner_id']!=u['id']:raise Error('无权访问此任务。',404)
        if t['clinic_id']:clinic_scope(u,t['clinic_id'])
    else:
        need(u,'front','nurse','care','manager','operations','finance')
        if t['clinic_id']:clinic_scope(u,t['clinic_id'])
    return t

@command('task.create','doctor,care,front','patient_id,clinic_id,visit_id,stage_id,doctor_id,kind,title,due_date')
def create_task(c,u,d,cfg):
    pid=d.i('patient_id');patient_access(c,u,pid,cfg);cid=d.i('clinic_id');clinic_scope(u,cid);did=d.i('doctor_id');kind=d.choice('kind',['followup','recall']);due=d.date('due_date')
    if due<cfg.today():raise Error('计划日期不能早于今天。')
    if u['role']=='doctor' and did!=u['doctor_id']:raise Error('请选择本人负责的复诊安排。')
    vid=d.d.get('visit_id') or None;sid=d.d.get('stage_id') or None
    if sid:
        s=one(c,'SELECT s.*,p.patient_id FROM stage s JOIN plan p ON p.id=s.plan_id WHERE s.id=?',(sid,))
        if s['patient_id']!=pid or s['doctor_id']!=did or s['clinic_id']!=cid:raise Error('阶段归属不一致。')
    if vid:
        v=visit_access(c,u,vid,cfg)
        if v['patient_id']!=pid or v['doctor_id']!=did or v['clinic_id']!=cid:raise Error('就诊归属不一致。')
    source='stage' if sid else 'visit' if vid else 'manual';sourceid=sid or vid or int.from_bytes(secrets.token_bytes(5),'big')
    return {'id':task(c,cfg,kind,d.s('title'),source,sourceid,pid,cid,did,sid,vid,due_date=due)}

@command('task.contact','doctor,care,front','id,version,outcome,note,next_date,public')
def contact_task(c,u,d,cfg):
    t=task_access(c,u,d.i('id'),cfg);version(t,d.i('version'));outcome=d.choice('outcome',['no_answer','contacted','good','needs_doctor','resolve','terminate'])
    if t['status'] in ['closed','terminated']:raise Error('任务已结束。',409)
    if t['status']=='needs_doctor' and outcome!='resolve':raise Error('临床反馈须由负责医生处理。',403)
    state=t['status'];due=t['due_date'];note=d.s('note')
    if outcome=='resolve':
        need(u,'doctor')
        if t['doctor_id']!=u['doctor_id'] or t['status']!='needs_doctor':raise Error('仅负责医生可以处理此反馈。',403)
        state='closed' if t['kind']=='followup' else 'open'
    elif outcome=='terminate':
        need(u,'doctor')
        if t['doctor_id']!=u['doctor_id']:raise Error('终止计划复诊须由负责医生决定。',403)
        state='terminated'
    elif outcome=='needs_doctor':state='needs_doctor'
    elif outcome=='no_answer':
        due=d.date('next_date')
        if due<=cfg.today():raise Error('未接通须安排未来再次联系日期。')
    elif outcome=='good':
        if t['kind']!='followup':raise Error('复诊任务不能仅因联系顺利就完成。')
        state='closed'
    add(c,'contact',task_id=t['id'],actor_id=u['id'],outcome=outcome,note=note,next_date=due,public=int(d.b('public')),at=cfg.stamp())
    c.execute('UPDATE task SET status=?,due_date=?,result=?,closed_at=?,version=version+1 WHERE id=?',(state,due,note,cfg.stamp() if state in ['closed','terminated'] else None,t['id']));return {'id':t['id']}

@command('task.feedback','patient','id,note')
def task_feedback(c,u,d,cfg):
    t=task_access(c,u,d.i('id'),cfg)
    if t['status'] in ['closed','terminated']:raise Error('该联系任务已归档，请联系门诊安排新的反馈。',409)
    add(c,'contact',task_id=t['id'],actor_id=u['id'],outcome='patient_feedback',note=d.s('note'),public=1,at=cfg.stamp());c.execute("UPDATE task SET status='needs_doctor',version=version+1 WHERE id=?",(t['id'],));return {'id':t['id']}

@command('task.assign','manager,operations','id,version,owner_id,due_date,reason')
def task_assign(c,u,d,cfg):
    t=task_access(c,u,d.i('id'),cfg);version(t,d.i('version'));a=one(c,'SELECT * FROM account WHERE id=? AND enabled=1',(d.i('owner_id'),))
    if t['clinic_id'] not in json.loads(a['clinic_ids']):raise Error('接替人没有相应门店权限。')
    roles=json.loads(a['roles'])
    if 'patient' in roles or 'lab' in roles or roles==['admin']:raise Error('该账号不能承担内部业务待办。')
    if t['status']=='needs_doctor' and a['doctor_id']!=t['doctor_id']:raise Error('临床反馈需先办理负责医生交接。')
    c.execute('UPDATE task SET owner_id=?,due_date=?,version=version+1 WHERE id=?',(a['id'],d.date('due_date'),t['id']));return {'id':t['id'],'reason':d.s('reason')}

@command('task.notify','front,care,manager,doctor','id,channel,result,note')
def task_notify(c,u,d,cfg):
    t=task_access(c,u,d.i('id'),cfg)
    nid=add(c,'notification',task_id=t['id'],channel=d.choice('channel',['电话','微信人工通知','现场','站内']),result=d.choice('result',['已尝试','已送达','对方已确认','失败']),note=d.s('note'),actor_id=u['id'],at=cfg.stamp());return {'id':nid}

@command('task.resolve','front,manager,operations,finance,doctor','id,version,result')
def resolve_task(c,u,d,cfg):
    t=task_access(c,u,d.i('id'),cfg);version(t,d.i('version'))
    if t['kind'] in ['booking','billing','recall','followup','transfer']:raise Error('此类任务由关联业务结果关闭，请办理对应业务。')
    if t['kind']=='balance_review':
        need(u,'front','finance')
        if c.execute("SELECT 1 FROM refund r JOIN payment p ON p.id=r.payment_id WHERE p.patient_id=? AND r.status IN('pending','approved','failed')",(t['patient_id'],)).fetchone():raise Error('退款尚未核验完成，不能结束余额核对。',409)
    if t['status']=='needs_doctor' and (u['role']!='doctor' or u['doctor_id']!=t['doctor_id']):raise Error('临床风险须负责医生处理。',403)
    if t['kind']=='coordination' and t['source_type']=='appointment':
        a=one(c,'SELECT * FROM appointment WHERE id=?',(t['source_id'],))
        if a['status']=='confirmed':
            check_slot(c,cfg,a['doctor_id'],a['patient_id'],a['clinic_id'],a['room_id'],a['service_id'],a['starts'],a['ends'],a['id'])
            if a['stage_id']:stage_ready(c,a['stage_id'],a['patient_id'],a['doctor_id'],a['clinic_id'])
    c.execute("UPDATE task SET status='closed',result=?,closed_at=?,version=version+1 WHERE id=?",(d.s('result'),cfg.stamp(),t['id']));return {'id':t['id']}

@command('complaint.create','front,patient','patient_id,clinic_id,visit_id,category,content,owner_id,due_date')
def complaint_create(c,u,d,cfg):
    pid=d.i('patient_id');patient_access(c,u,pid,cfg);cid=d.i('clinic_id')
    if u['role']!='patient':clinic_scope(u,cid)
    if not c.execute('SELECT 1 FROM patient_clinic WHERE patient_id=? AND clinic_id=?',(pid,cid)).fetchone():raise Error('患者没有该门店业务关联。')
    if u['role']=='patient':
        owner=next((x for x in rows(c,"SELECT * FROM account WHERE enabled=1 ORDER BY id") if cid in json.loads(x['clinic_ids']) and set(json.loads(x['roles']))&{'clinic_admin','manager','operations'}),None)
        if not owner:raise Error('门诊尚未配置服务负责人，请联系前台。',409)
    else:owner=one(c,'SELECT * FROM account WHERE id=? AND enabled=1',(d.i('owner_id'),))
    if cid not in json.loads(owner['clinic_ids']) or not set(json.loads(owner['roles']))&{'clinic_admin','manager','operations'}:raise Error('投诉应交由有门店权限的管理人员牵头。')
    vid=d.d.get('visit_id') or None
    if vid and visit_access(c,u,vid,cfg)['patient_id']!=pid:raise Error('就诊与患者不一致。')
    return {'id':add(c,'complaint',patient_id=pid,clinic_id=cid,visit_id=vid,category=d.choice('category',['临床','费用','资金','服务']),content=d.s('content'),owner_id=owner['id'],due_date=(cfg.now().date()+timedelta(days=3)).isoformat() if u['role']=='patient' else d.date('due_date'),actor_id=u['id'],at=cfg.stamp())}

@command('complaint.resolve','manager,operations','id,version,status,result')
def complaint_resolve(c,u,d,cfg):
    x=one(c,'SELECT * FROM complaint WHERE id=?',(d.i('id'),));clinic_scope(u,x['clinic_id']);version(x,d.i('version'));state=d.choice('status',['review','closed'])
    if state=='closed':
        if c.execute("SELECT 1 FROM refund r JOIN payment p ON p.id=r.payment_id WHERE p.patient_id=? AND r.status IN('pending','approved','failed')",(x['patient_id'],)).fetchone():raise Error('相关患者仍有退款待处理，完成核实前不能关闭争议。',409)
        if x['visit_id'] and c.execute("SELECT 1 FROM approval WHERE target_id=? AND kind IN('clinical','discount') AND status='pending'",(x['visit_id'],)).fetchone():raise Error('相关临床或费用事项尚未核准。',409)
    c.execute('UPDATE complaint SET status=?,result=?,version=version+1 WHERE id=?',(state,d.s('result'),x['id']));return {'id':x['id']}

@command('import.preview','admin','source,rows')
def import_preview(c,u,d,cfg):
    need_maintenance(c,u)
    source=d.s('source',maximum=80);entries=d.arr('rows',minimum=1,maximum=200);report=[]
    for n,row in enumerate(entries,1):
        errors=[]
        if not isinstance(row,dict):errors.append('不是对象');row={}
        if set(row)-{'old_id','name','birth_date','phone','address','email','emergency_name','emergency_phone','clinic_id'}:errors.append('包含未定义字段')
        for k in ['old_id','name','phone','clinic_id']:
            if not row.get(k):errors.append(k+'缺失')
        if row.get('birth_date'):
            try:
                birth=date.fromisoformat(row['birth_date'])
                if birth.isoformat()>cfg.today():errors.append('出生日期在未来')
            except (ValueError,TypeError):errors.append('出生日期错误')
        else:errors.append('出生日期未知：可导入为待核')
        if not c.execute('SELECT 1 FROM clinic WHERE id=?',(row.get('clinic_id'),)).fetchone():errors.append('门店不存在')
        existing=one(c,'SELECT patient_id FROM legacy_mapping WHERE source=? AND old_id=?',(source,str(row.get('old_id',''))),False)
        report.append({'row':n,'errors':errors,'existing_patient_id':existing['patient_id'] if existing else None,'fatal':any(x!='出生日期未知：可导入为待核' for x in errors)})
    h=digest(js({'source':source,'rows':entries}));old=one(c,'SELECT * FROM import_batch WHERE digest=?',(h,),False)
    if old:return {'id':old['id'],'report':json.loads(old['report']),'existing':True}
    return {'id':add(c,'import_batch',digest=h,kind=source,rows_json=js(entries),report=js(report),actor_id=u['id'],at=cfg.stamp()),'report':report}

@command('import.commit','operations','id,reason')
def import_commit(c,u,d,cfg):
    batch=one(c,'SELECT * FROM import_batch WHERE id=?',(d.i('id'),))
    if batch['status']=='imported':return {'id':batch['id'],'already_imported':True}
    entries=json.loads(batch['rows_json']);report=json.loads(batch['report'])
    if any(x['fatal'] for x in report):raise Error('预检仍有错误，请修正文件后重试，不会部分导入。')
    imported=[]
    for row in entries:
        cid=row['clinic_id'];clinic_scope(u,cid);oldid=str(row['old_id'])
        old=one(c,'SELECT patient_id FROM legacy_mapping WHERE source=? AND old_id=?',(batch['kind'],oldid),False)
        if old:continue
        fields={k:row.get(k) or '' for k in ['name','phone','address','email','emergency_name','emergency_phone']}
        if len(fields['name'])>80 or not 6<=len(fields['phone'])<=30:raise Error('姓名或电话格式不正确，请重新预检。')
        pid=add(c,'patient',number='P-'+secrets.token_hex(4).upper(),birth_date=row.get('birth_date') or None,created_at=cfg.stamp(),**fields)
        c.execute('INSERT INTO patient_clinic VALUES(?,?)',(pid,cid));c.execute('INSERT INTO legacy_mapping VALUES(?,?,?)',(batch['kind'],oldid,pid));imported.append(pid)
    c.execute("UPDATE import_batch SET status='imported' WHERE id=?",(batch['id'],));return {'id':batch['id'],'imported_patient_ids':imported,'reason':d.s('reason')}

from .core import *
from .finance import scope_sql,quarter_report,daily_report
from .commands_care import appointment_access,completed_items
from .commands_ops import task_access


DATA_ROLES={
  'patients':['front','doctor','nurse','care','operations','finance','admin','patient'],
  'appointments':['front','doctor','nurse','manager','operations','patient'],
  'visits':['front','doctor','nurse','care','patient'],
  'plans':['front','doctor','nurse','care','patient'],
  'labs':['front','doctor','nurse','lab','manager'],
  'invoices':['front','finance','manager','patient'],
  'payments':['front','finance','patient'],
  'refunds':['front','finance','operations','patient'],
  'tasks':['front','doctor','nurse','care','manager','operations','finance','patient'],
  'complaints':['front','manager','operations','patient'],
  'costs':['finance','operations'],
  'schedules':['front','doctor','nurse','manager','operations'],
  'workhours':['doctor','manager','operations','finance'],
  'approvals':['operations','manager','finance','doctor','admin'],
  'accounts':['admin'],'doctors':['operations'],'qualifications':['operations'],
  'services':['operations','finance','front','doctor'],'clinics':['operations','manager'],
  'rooms':['operations','manager'],'materials':['nurse','doctor','finance','manager'],
  'periods':['finance','operations'],'imports':['admin','operations'],'audit':['admin'],'settings':['operations','finance','admin'],
}


def permitted_patients(c,u,cfg):
    if u['role']=='patient':return [r[0] for r in c.execute('SELECT id FROM patient WHERE id=? UNION SELECT patient_id FROM guardian WHERE account_id=? AND active=1 AND expires_on>=?',(u['patient_id'],u['id'],cfg.today()))]
    if u['role']=='doctor':return [r[0] for r in c.execute("SELECT patient_id FROM visit WHERE doctor_id=? UNION SELECT patient_id FROM plan WHERE doctor_id=? UNION SELECT patient_id FROM appointment WHERE doctor_id=? AND status IN('confirmed','arrived') UNION SELECT p.patient_id FROM stage s JOIN plan p ON p.id=s.plan_id WHERE s.doctor_id=? UNION SELECT patient_id FROM access_grant WHERE account_id=? AND active=1 AND expires_on>=?",(u['doctor_id'],u['doctor_id'],u['doctor_id'],u['doctor_id'],u['id'],cfg.today()))]
    if has_role(u,'front','nurse','care','manager','operations','finance'):
        w,a=scope_sql(u,'clinic_id');return [r[0] for r in c.execute('SELECT DISTINCT patient_id FROM patient_clinic WHERE '+w,a)]
    return []

def in_ids(column,ids):return (column+' IN('+','.join('?'*len(ids))+')',ids) if ids else ('0=1',[])

def list_data(c,u,cfg,kind,q='',page=1,status='',clinic_id=0,day='',size=20,patient_id=0):
    if len(q)>100:raise Error('搜索内容过长。')
    args=[];filters=[];search=[];orderby='x.id DESC'
    patients=permitted_patients(c,u,cfg)
    kinds={
      'patients':('patient x','x.*','x.name,x.number,x.phone',None,'x.id',None),
      'appointments':('appointment x JOIN patient p ON p.id=x.patient_id JOIN doctor d ON d.id=x.doctor_id JOIN clinic k ON k.id=x.clinic_id LEFT JOIN room r ON r.id=x.room_id','x.*,p.name AS patient_name,d.name AS doctor_name,k.name AS clinic_name,r.name AS room_name','p.name,x.number,x.reason','x.clinic_id','x.patient_id','x.doctor_id'),
      'visits':('visit x JOIN patient p ON p.id=x.patient_id JOIN doctor d ON d.id=x.doctor_id JOIN clinic k ON k.id=x.clinic_id','x.id,x.appointment_id,x.patient_id,x.doctor_id,x.clinic_id,x.stage_id,x.arrived_at,x.started_at,x.ended_at,x.confirmed_at,x.status,x.revision,x.version,p.name AS patient_name,d.name AS doctor_name,k.name AS clinic_name','p.name','x.clinic_id','x.patient_id','x.doctor_id'),
      'plans':('plan x JOIN patient p ON p.id=x.patient_id JOIN doctor d ON d.id=x.doctor_id JOIN clinic k ON k.id=x.clinic_id JOIN plan_version pv ON pv.plan_id=x.id AND pv.number=x.current_version','x.*,p.name AS patient_name,d.name AS doctor_name,k.name AS clinic_name,pv.quote_cents,pv.status AS version_status,(SELECT COUNT(*) FROM stage s WHERE s.version_id=pv.id) AS stage_count,(SELECT COUNT(*) FROM stage s WHERE s.version_id=pv.id AND s.status=\'done\') AS done_count','p.name,x.title','x.clinic_id','x.patient_id',None),
      'labs':('lab_order x JOIN lab_partner l ON l.id=x.partner_id JOIN stage s ON s.id=x.stage_id','x.*,l.name AS partner_name,s.title AS stage_title','x.number,x.instructions','x.clinic_id','x.patient_id','x.doctor_id'),
      'invoices':('invoice x JOIN visit v ON v.id=x.visit_id JOIN patient p ON p.id=v.patient_id JOIN doctor d ON d.id=v.doctor_id JOIN invoice_version iv ON iv.invoice_id=x.id AND iv.number=x.current_version','x.*,v.patient_id,v.clinic_id,v.doctor_id,v.ended_at,v.revision AS visit_revision,p.name AS patient_name,d.name AS doctor_name,iv.total_cents,iv.clinical_revision','p.name,x.number','v.clinic_id','v.patient_id',None),
      'payments':('payment x JOIN patient p ON p.id=x.patient_id','x.*,p.name AS patient_name','p.name,x.reference','x.clinic_id','x.patient_id',None),
      'refunds':('refund x JOIN payment py ON py.id=x.payment_id JOIN patient p ON p.id=py.patient_id','x.*,py.patient_id,py.clinic_id,p.name AS patient_name,py.reference AS original_reference','p.name,x.reason','py.clinic_id','py.patient_id',None),
      'tasks':('task x LEFT JOIN patient p ON p.id=x.patient_id LEFT JOIN doctor d ON d.id=x.doctor_id LEFT JOIN account a ON a.id=x.owner_id','x.*,p.name AS patient_name,d.name AS doctor_name,a.display_name AS owner_name','x.title,p.name','x.clinic_id','x.patient_id','x.doctor_id'),
      'complaints':('complaint x JOIN patient p ON p.id=x.patient_id LEFT JOIN account a ON a.id=x.owner_id','x.*,p.name AS patient_name,a.display_name AS owner_name','p.name,x.content','x.clinic_id','x.patient_id',None),
      'costs':('cost x JOIN clinic k ON k.id=x.clinic_id LEFT JOIN doctor d ON d.id=x.doctor_id','x.*,k.name AS clinic_name,d.name AS doctor_name','x.reference,x.note','x.clinic_id',None,None),
      'schedules':('schedule x JOIN doctor d ON d.id=x.doctor_id JOIN clinic k ON k.id=x.clinic_id','x.*,d.name AS doctor_name,k.name AS clinic_name','d.name,k.name','x.clinic_id',None,'x.doctor_id'),
      'workhours':('workhour x JOIN schedule s ON s.id=x.schedule_id JOIN doctor d ON d.id=s.doctor_id JOIN clinic k ON k.id=s.clinic_id','x.*,s.doctor_id,s.clinic_id,d.name AS doctor_name,k.name AS clinic_name','d.name,k.name','s.clinic_id',None,'s.doctor_id'),
      'approvals':('approval x JOIN account a ON a.id=x.requested_by','x.*,a.display_name AS requested_name','x.kind,x.reason',None,None,None),
      'accounts':('account x','x.id,x.username,x.display_name,x.roles,x.clinic_ids,x.doctor_id,x.patient_id,x.lab_id,x.enabled,x.must_change,x.version','x.username,x.display_name',None,None,None),
      'doctors':('doctor x','x.*','x.name,x.code,x.expertise',None,None,None),
      'qualifications':('qualification x JOIN doctor d ON d.id=x.doctor_id','x.*,d.name AS doctor_name','d.name,x.category',None,None,None),
      'services':('service x','x.*','x.code,x.name,x.category',None,None,None),
      'clinics':('clinic x','x.*','x.name',None,None,None),
      'rooms':('room x JOIN clinic k ON k.id=x.clinic_id','x.*,k.name AS clinic_name','x.name,k.name','x.clinic_id',None,None),
      'materials':('material_lot x JOIN material m ON m.id=x.material_id JOIN clinic k ON k.id=x.clinic_id','x.*,m.name,m.unit,k.name AS clinic_name,x.received_milli-(SELECT COALESCE(SUM(quantity_milli),0) FROM material_use mu WHERE mu.lot_id=x.id) AS remaining_milli','m.name,x.lot','x.clinic_id',None,None),
      'periods':('period_snapshot x JOIN account a ON a.id=x.actor_id','x.*,a.display_name AS actor_name','x.quarter,x.reason',None,None,None),
      'imports':('import_batch x','x.id,x.digest,x.kind,x.report,x.status,x.actor_id,x.at','x.kind',None,None,None),
      'audit':('audit x LEFT JOIN account a ON a.id=x.actor_id','x.*,a.display_name AS actor_name','x.action,x.entity_id,a.display_name',None,None,None),
      'settings':('setting x','x.*','x.key',None,None,None),
    }
    if kind not in kinds:raise Error('未知资料类型。',404)
    need(u,*DATA_ROLES[kind]);table,fields,searchcols,ccol,pcol,dcol=kinds[kind]
    if kind in ['audit','imports'] and has_role(u,'admin'):need_maintenance(c,u)
    if kind=='accounts':
        ids=[a['id'] for a in rows(c,'SELECT * FROM account') if account_in_scope(c,u,a)]
        w,a=in_ids('x.id',ids);filters.append(w);args+=a
    if patient_id:
        if not pcol:raise Error('该列表不支持按患者筛选。')
        patient_id=patient_access(c,u,patient_id,cfg)['id'];filters.append(pcol+'=?');args.append(patient_id)
    if kind=='patients':
        filters.append('x.merged_into IS NULL')
        if u['role']=='admin':fields='x.id,x.number,x.name'
        else:w,a=in_ids('x.id',patients);filters.append(w);args+=a
    elif u['role']=='lab':filters.append('x.partner_id=?');args.append(u['lab_id'])
    else:
        if pcol and u['role'] in ['patient','doctor']:
            if kind=='tasks' and u['role']=='doctor':filters.append('(x.doctor_id=? OR x.owner_id=?)');args+=[u['doctor_id'],u['id']]
            else:w,a=in_ids(pcol,patients);filters.append(w);args+=a
        if ccol and u['role']!='patient':
            w,a=scope_sql(u,ccol)
            if kind=='plans' and u['role']=='doctor':
                sw,sa=scope_sql(u,'s.clinic_id');w='('+w+' OR EXISTS(SELECT 1 FROM stage s JOIN plan_version sp ON sp.id=s.version_id WHERE s.plan_id=x.id AND sp.number=x.current_version AND s.doctor_id=? AND '+sw+'))';a+=[u['doctor_id'],*sa]
            filters.append(w);args+=a
        if dcol and u['role']=='doctor' and kind in ['appointments','visits','schedules','workhours','labs']:filters.append(dcol+'=?');args.append(u['doctor_id'])
    if kind=='tasks' and u['role']=='patient':filters.append("x.kind IN('recall','followup')")
    if kind=='tasks' and u['role']=='finance':filters.append("x.kind IN('billing','balance_review','arrears')")
    if kind=='approvals':
        if u['role']=='admin':filters.append("x.kind='account'")
        else:
            cw,ca=scope_sql(u,'x.clinic_id');filters.append('(x.clinic_id IS NULL OR '+cw+')');args+=ca
            if u['role']=='doctor':filters.append("x.kind='clinical'")
            elif not u['doctor_id']:filters.append("x.kind<>'clinical'")
            if u['role']=='manager':filters.append("x.kind='discount'")
    if kind=='clinics':w,a=scope_sql(u,'x.id');filters.append(w);args+=a
    if clinic_id and ccol:filters.append(ccol+'=?');args.append(clinic_id)
    if status:
        statuscols={'patients':None,'accounts':None,'doctors':None,'services':None,'clinics':None,'rooms':None,'schedules':None,'materials':None,'settings':None,'audit':None,'qualifications':'x.status','periods':'x.status'}
        col=statuscols.get(kind,'x.status')
        if kind not in ['invoices'] and col:
            if status=='active' and kind=='tasks':filters.append("x.status NOT IN('closed','terminated')")
            else:filters.append(col+'=?');args.append(status)
    if day:
        date.fromisoformat(day);nextday=(date.fromisoformat(day)+timedelta(days=1)).isoformat();col={'appointments':'x.starts','schedules':'x.starts','visits':'x.arrived_at','payments':'x.happened_at','tasks':'x.due_date'}.get(kind)
        if col:filters.append(col+'>=? AND '+col+'<?');args+=[day,nextday]
    if q:filters.append('('+' OR '.join(x+' LIKE ?' for x in searchcols.split(','))+')');args+=['%'+q+'%']*len(searchcols.split(','))
    sql='SELECT '+fields+' FROM '+table+' WHERE '+(' AND '.join(filters) if filters else '1=1')
    count=c.execute('SELECT COUNT(*) FROM ('+sql+')',args).fetchone()[0];size=min(max(size,1),100);page=min(max(page,1),max(1,(count+size-1)//size))
    if kind in ['appointments','schedules']:orderby='x.starts DESC,x.id DESC'
    if kind=='tasks':orderby="CASE WHEN x.status IN('closed','terminated') THEN 1 ELSE 0 END,x.due_date,x.id"
    result=rows(c,sql+' ORDER BY '+orderby+' LIMIT ? OFFSET ?',[*args,size,(page-1)*size])
    for x in result:
        if kind=='tasks' and (u['role']=='patient' or u['role'] in ['clinic_admin','operations','manager'] and x['kind'] in ['recall','followup','clinical_review']):x.pop('result',None)
        if kind=='invoices':x.update(invoice_balance(c,x['id']));x['needs_reissue']=x['clinical_revision']!=x['visit_revision']
        if kind=='payments':x['available_cents']=payment_available(c,x['id'])
        if kind=='patients' and u['role']!='admin':x['allergies']=rows(c,'SELECT name,source FROM allergy WHERE patient_id=? AND active=1',(x['id'],))
        if kind=='services':
            x['prices']=rows(c,'SELECT * FROM price WHERE service_id=? ORDER BY effective_from DESC,id DESC',(x['id'],))
        if kind in ['periods']:
            report=json.loads(x.pop('report'));x['totals']=report['totals'];x['clinic_ids']=report['clinic_ids']
            if not set(report['clinic_ids'])<=set(u['clinic_ids']):raise Error('核算范围超出授权，不能查看。',403)
        if kind=='approvals':x['payload']=json.loads(x['payload'])
        if kind=='accounts':x['roles']=json.loads(x['roles']);x['clinic_ids']=json.loads(x['clinic_ids'])
        if kind=='labs' and u['role']=='lab':
            x['patient_label']='病例 #'+str(x.pop('patient_id'));x.pop('doctor_id',None)
    return {'items':result,'total':count,'page':page,'size':size}


def detail(c,u,cfg,kind,id):
    if kind=='patient':
        p=patient_access(c,u,id,cfg);p['allergies']=rows(c,'SELECT * FROM allergy WHERE patient_id=? AND active=1',(p['id'],))
        w,a=('1=1',[]) if u['role']=='patient' else scope_sql(u,'v.clinic_id')
        p['visits']=rows(c,'SELECT v.id,v.arrived_at,v.confirmed_at,v.guidance,v.status,d.name AS doctor_name,k.name AS clinic_name FROM visit v JOIN doctor d ON d.id=v.doctor_id JOIN clinic k ON k.id=v.clinic_id WHERE v.patient_id=? AND '+w+' ORDER BY v.arrived_at DESC',[p['id'],*a])
        if u['role'] in ['finance','clinic_admin','operations','manager']:
            for v in p['visits']:v.pop('guidance',None)
        pw,pa=('1=1',[]) if u['role']=='patient' else scope_sql(u,'clinic_id')
        p['plans']=rows(c,'SELECT id,title,status FROM plan WHERE patient_id=? AND '+pw+' ORDER BY id DESC',[p['id'],*pa])
        if not has_role(u,*DATA_ROLES['plans']):p['plans']=[]
        if not has_role(u,*DATA_ROLES['visits']):p['visits']=[]
        return p
    if kind=='appointment':
        a=appointment_access(c,u,id,cfg);a['events']=rows(c,'SELECT e.*,u.display_name AS actor_name FROM appointment_event e JOIN account u ON u.id=e.actor_id WHERE appointment_id=? ORDER BY e.id',(id,));return a
    if kind=='plan':
        need(u,'front','doctor','nurse','care','patient')
        p=plan_access(c,u,id,cfg);p['patient_name']=canonical(c,p['patient_id'])['name'];p['versions']=rows(c,'SELECT * FROM plan_version WHERE plan_id=? ORDER BY number DESC',(id,));p['current']=next(x for x in p['versions'] if x['number']==p['current_version']);p['stages']=rows(c,'SELECT s.*,d.name AS doctor_name,k.name AS clinic_name FROM stage s JOIN doctor d ON d.id=s.doctor_id JOIN clinic k ON k.id=s.clinic_id WHERE s.version_id=? ORDER BY position',(p['current']['id'],))
        for s in p['stages']:
            s['items']=rows(c,'SELECT * FROM planned_item WHERE stage_id=?',(s['id'],));done=completed_items(c,s['id'])
            for x in s['items']:x['performed_milli']=done.get((x['service_id'],x['tooth']),0)
            s['appointment']=one(c,"SELECT id,starts,status FROM appointment WHERE stage_id=? AND status IN('requested','confirmed','arrived') ORDER BY id DESC LIMIT 1",(s['id'],),False)
            s['lab']=one(c,"SELECT id,number,status,due_date FROM lab_order WHERE stage_id=? AND status<>'cancelled' ORDER BY id DESC LIMIT 1",(s['id'],),False)
        p['alternative_group']=(one(c,'SELECT group_name FROM plan_choice WHERE plan_id=?',(id,),False) or {}).get('group_name','')
        p['consents']=rows(c,'SELECT c.* FROM consent c JOIN plan_version pv ON pv.id=c.plan_version_id WHERE pv.plan_id=? ORDER BY c.id DESC',(id,));p['events']=rows(c,'SELECT * FROM plan_event WHERE plan_id=? ORDER BY id DESC',(id,));return p
    if kind=='visit':
        need(u,'front','doctor','nurse','care','patient')
        v=visit_access(c,u,id,cfg);v['patient']=canonical(c,v['patient_id']);v['allergies']=rows(c,'SELECT * FROM allergy WHERE patient_id=? AND active=1',(v['patient_id'],));v['items']=rows(c,'SELECT * FROM treatment WHERE visit_id=? AND revision=? ORDER BY id',(id,v['revision']));v['invoice']=one(c,'SELECT id,number FROM invoice WHERE visit_id=?',(id,),False)
        if u['role']=='doctor':
            v['events']=rows(c,'SELECT * FROM visit_event WHERE visit_id=? ORDER BY id',(id,))
            v['draft']=one(c,'SELECT * FROM draft WHERE visit_id=?',(id,),False)
            if v['draft']:v['draft']['items']=json.loads(v['draft']['items'])
            v['history']=rows(c,'SELECT * FROM clinical_revision WHERE visit_id=? ORDER BY number',(id,))
        else:v.pop('note',None)
        return v
    if kind=='invoice':
        need(u,'front','finance','manager','patient');i=invoice_access(c,u,id,cfg);i.update(invoice_balance(c,id));i['patient_name']=canonical(c,i['patient_id'])['name'];i['versions']=rows(c,'SELECT * FROM invoice_version WHERE invoice_id=? ORDER BY number DESC',(id,))
        for v in i['versions']:
            v['lines']=json.loads(v['lines'])
            if u['role']=='patient':v['reason']=v.get('public_reason') or '此历史版本未单独登记公开说明，可向门诊申请费用核对。'
        i['discounts']=rows(c,'SELECT d.*,a.reason,(SELECT r.at FROM discount_reversal r WHERE r.discount_id=d.id) AS reversed_at FROM discount d JOIN approval a ON a.id=d.approval_id WHERE d.visit_id=? ORDER BY d.id',(i['visit_id'],))
        i['current']=next(v for v in i['versions'] if v['number']==i['current_version']);i['allocations']=rows(c,'SELECT a.*,p.method,p.reference,p.kind FROM allocation a JOIN payment p ON p.id=a.payment_id WHERE a.invoice_id=? ORDER BY a.id DESC',(id,));i['payments']=rows(c,'SELECT id,kind,amount_cents,method,reference,status,happened_at FROM payment WHERE patient_id=? ORDER BY id DESC',(i['patient_id'],))
        for p in i['payments']:p['available_cents']=payment_available(c,p['id'])
        if u['role']!='patient':
            i['payments']=[p for p in i['payments'] if one(c,'SELECT clinic_id FROM payment WHERE id=?',(p['id'],))['clinic_id'] in u['clinic_ids']]
        i['refunds']=rows(c,'SELECT r.* FROM refund r JOIN payment p ON p.id=r.payment_id WHERE p.patient_id=? ORDER BY r.id DESC',(i['patient_id'],));progress=installment_progress(c,cfg,id);i['installments']=progress.pop('items');i['installment_summary']=progress
        if u['role']!='patient':i['refunds']=[r for r in i['refunds'] if one(c,'SELECT clinic_id FROM payment WHERE id=?',(r['payment_id'],))['clinic_id'] in u['clinic_ids']]
        return i
    if kind=='lab':
        need(u,'front','doctor','nurse','lab','manager');x=one(c,'SELECT * FROM lab_order WHERE id=?',(id,))
        if u['role']=='lab':
            if x['partner_id']!=u['lab_id']:raise Error('无权访问此加工单。',404)
            x['patient_label']='病例 #'+str(x.pop('patient_id'))
        else:
            clinic_scope(u,x['clinic_id']);x['patient_name']=canonical(c,x['patient_id'])['name']
            if u['role']=='doctor' and x['doctor_id']!=u['doctor_id']:raise Error('无权访问其他医生委托。',404)
        x['events']=rows(c,'SELECT e.*,a.display_name AS actor_name FROM lab_event e JOIN account a ON a.id=e.actor_id WHERE e.order_id=? ORDER BY e.id',(id,));return x
    if kind=='task':
        t=task_access(c,u,id,cfg)
        if t['patient_id']:t['patient_name']=canonical(c,t['patient_id'])['name']
        extra=" AND (a.id=? OR e.public=1)" if u['role']=='patient' else '';args=[id]+([u['id']] if u['role']=='patient' else [])
        t['contacts']=rows(c,'SELECT e.*,a.display_name AS actor_name FROM contact e JOIN account a ON a.id=e.actor_id WHERE e.task_id=?'+extra+' ORDER BY e.id DESC',args)
        if u['role']=='patient':t.pop('result',None)
        if u['role'] in ['clinic_admin','operations','manager'] and t['kind'] in ['recall','followup','clinical_review']:t['contacts']=[];t.pop('result',None)
        if t['kind']=='transfer' and u['role']=='doctor':t['handoff']=one(c,'SELECT summary FROM transfer WHERE id=? AND to_doctor_id=?',(t['source_id'],u['doctor_id']))
        if u['role']!='patient':
            t['notifications']=rows(c,'SELECT * FROM notification WHERE task_id=? ORDER BY id DESC',(id,))
            if u['role'] in ['clinic_admin','operations','manager'] and t['kind'] in ['recall','followup','clinical_review']:
                for n in t['notifications']:n.pop('note',None)
        return t
    if kind=='period':
        need(u,'finance','operations');s=one(c,'SELECT * FROM period_snapshot WHERE id=?',(id,));s['report']=json.loads(s['report'])
        if not set(s['report']['clinic_ids'])<=set(u['clinic_ids']):raise Error('核算范围超出授权。',403)
        s['distributions']=rows(c,'SELECT * FROM distribution WHERE snapshot_id=?',(id,));return s
    raise Error('未知详情类型。',404)


def dashboard(c,u,cfg):
    if u['role']=='admin':return {'accounts':c.execute('SELECT COUNT(*) FROM account').fetchone()[0],'pending':c.execute("SELECT COUNT(*) FROM approval WHERE kind='account' AND status='pending'").fetchone()[0],'recent_audit':rows(c,'SELECT action,at FROM audit ORDER BY id DESC LIMIT 8')}
    if u['role']=='lab':
        r=list_data(c,u,cfg,'labs',size=100);return {'labs':r['items'],'total':r['total']}
    pids=permitted_patients(c,u,cfg);pw,pa=in_ids('a.patient_id',pids)
    if u['role']=='patient':
        appointments=rows(c,"SELECT a.*,d.name AS doctor_name,k.name AS clinic_name,k.address FROM appointment a JOIN doctor d ON d.id=a.doctor_id JOIN clinic k ON k.id=a.clinic_id WHERE "+pw+" AND a.status IN('requested','confirmed') AND a.ends>? ORDER BY a.starts LIMIT 6",[*pa,cfg.stamp()]);plans=list_data(c,u,cfg,'plans',size=10)['items'];tasks=list_data(c,u,cfg,'tasks',status='active',size=10)['items'];pay=list_data(c,u,cfg,'payments',size=100)['items'];inv=list_data(c,u,cfg,'invoices',size=100)['items'];return {'appointments':appointments,'plans':plans,'tasks':tasks,'wallet_cents':sum(x['available_cents'] for x in pay),'due_cents':sum(x['due_cents'] for x in inv)}
    ap=list_data(c,u,cfg,'appointments',day=cfg.today(),size=100)['items'] if has_role(u,'front','doctor','nurse','manager','operations') else []
    tasks=list_data(c,u,cfg,'tasks',status='active',size=100)['items'];cw,ca=scope_sql(u,'v.clinic_id')
    pending=c.execute('SELECT COUNT(*) FROM visit v LEFT JOIN invoice i ON i.visit_id=v.id WHERE '+cw+" AND v.confirmed_at IS NOT NULL AND i.id IS NULL",ca).fetchone()[0]
    pw,pa=scope_sql(u,'p.clinic_id');pay_pending=c.execute("SELECT COUNT(*) FROM payment p WHERE "+pw+" AND p.status='pending'",pa).fetchone()[0] if u['role']=='finance' else 0
    refunds=c.execute("SELECT COUNT(*) FROM refund r JOIN payment p ON p.id=r.payment_id WHERE "+pw+" AND r.status IN('approved','failed')",pa).fetchone()[0] if u['role']=='finance' else 0
    return {'appointments':sorted(ap,key=lambda x:x['starts']),'tasks':tasks,'counts':{'today':len(ap),'arrived':sum(bool(x['arrived']) for x in ap),'waiting':sum(x['status']=='arrived' for x in ap),'billing':pending,'pending_payments':pay_pending,'approved_refunds':refunds,'active_tasks':len(tasks),'overdue':sum(x['due_date']<cfg.today() for x in tasks),'review':sum(x['status']=='needs_doctor' for x in tasks)}}


def metrics(c,u,cfg,start,end):
    need(u,'manager','operations','finance');cw,ca=scope_sql(u,'clinic_id')
    ap=rows(c,'SELECT id,status,arrived,channel,starts FROM appointment WHERE '+cw+' AND starts>=? AND starts<?',ca+[start,end]);counts={s:sum(x['status']==s for x in ap) for s in ['requested','confirmed','arrived','completed','cancelled_patient','cancelled_clinic','rescheduled','missed','declined']}
    arrived=sum(x['arrived'] and x['channel']!='现场' for x in ap);denom=arrived+counts['cancelled_patient']+counts['missed'];unresolved=sum(x['status'] in ['requested','confirmed'] and x['channel']!='现场' for x in ap)
    vw,va=scope_sql(u,'v.clinic_id');visits=rows(c,'SELECT v.id,v.ended_at,v.confirmed_at,i.first_issued_at FROM visit v LEFT JOIN invoice i ON i.visit_id=v.id WHERE '+vw+' AND v.ended_at>=? AND v.ended_at<?',va+[start,end]);durations=[];missing=[]
    for v in visits:
        if not v['first_issued_at']:missing.append(v['id']);continue
        val=(datetime.fromisoformat(v['first_issued_at'])-datetime.fromisoformat(v['ended_at'])).total_seconds()/60
        if val>=0:durations.append(val)
        else:missing.append(v['id'])
    durations.sort()
    return {'counts':counts,'denominator':denom,'arrived':arrived,'patient_cancel_rate':counts['cancelled_patient']/denom if denom else None,'missed_rate':counts['missed']/denom if denom else None,'unresolved':unresolved,'walkins':sum(x['channel']=='现场' for x in ap),'median_minutes':(__import__('statistics').median(durations)) if durations else None,'p90_minutes':durations[min(len(durations)-1,__import__('math').ceil(len(durations)*.9)-1)] if durations else None,'missing_visit_ids':missing,'appointment_ids':[x['id'] for x in ap],'visit_ids':[x['id'] for x in visits],'basis':'计划就诊日期队列；门店取消与改约转出单列；尚未核实不视为爽约。等待以真实结束至首次出单计算。'}

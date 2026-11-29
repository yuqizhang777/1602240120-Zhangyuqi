from .core import *


def appointment_access(c,u,aid,cfg):
    a=one(c,'SELECT * FROM appointment WHERE id=?',(aid,));patient_access(c,u,a['patient_id'],cfg)
    if u['role']!='patient':clinic_scope(u,a['clinic_id'])
    return a

def make_booking(c,u,d,cfg,replaces=None,confirm=False):
    pid=d.i('patient_id')
    if u['role']=='patient':patient_access(c,u,pid,cfg)
    else:patient_access(c,u,pid,cfg)
    cid=d.i('clinic_id');did=d.i('doctor_id');sid=d.i('service_id');s=one(c,'SELECT * FROM service WHERE id=? AND active=1',(sid,))
    if u['role']!='patient':clinic_scope(u,cid)
    one(c,'SELECT id FROM clinic WHERE id=? AND active=1',(cid,));one(c,'SELECT id FROM doctor WHERE id=? AND active=1',(did,))
    start=d.ts('starts');minutes=d.i('minutes',s['minutes'],minimum=5,maximum=240)
    if start<=cfg.stamp() or datetime.fromisoformat(start).minute%15:raise Error('预约须选择未来15分钟步长的开始时间。')
    end=(datetime.fromisoformat(start)+timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S');stage_id=d.d.get('stage_id') or None
    if stage_id:
        st=one(c,'SELECT s.*,p.patient_id,p.status AS plan_status,pv.status AS version_status,pv.number AS number,p.current_version FROM stage s JOIN plan p ON p.id=s.plan_id JOIN plan_version pv ON pv.id=s.version_id WHERE s.id=?',(stage_id,))
        if st['patient_id']!=pid or st['doctor_id']!=did or st['clinic_id']!=cid or st['status']!='planned' or st['plan_status']!='active' or st['number']!=st['current_version']:raise Error('疗程阶段与预约安排不匹配或尚未生效。')
        if c.execute("SELECT 1 FROM appointment WHERE stage_id=? AND status IN('requested','confirmed','arrived') AND id<>?",(stage_id,replaces or 0)).fetchone():raise Error('该阶段已有有效预约或申请，请查看原安排。',409)
    if c.execute("SELECT 1 FROM appointment WHERE patient_id=? AND status IN('requested','confirmed','arrived') AND starts<? AND ends>? AND id<>?",(pid,end,start,replaces or 0)).fetchone():raise Error('患者在该时段已有申请或预约。',409)
    rid=d.d.get('room_id') or None;occupied=end
    if confirm:
        need(u,'front')
        if not rid:raise Error('确认预约须选择诊室。')
        p=canonical(c,pid)
        if not all(p[k] for k in ['birth_date','address','emergency_name','emergency_phone']):raise Error('请先补齐出生日期、账单地址和紧急联系人资料。')
        if stage_id:stage_ready(c,stage_id,pid,did,cid)
        occupied=check_slot(c,cfg,did,pid,cid,rid,sid,start,end,replaces or 0)
    aid=add(c,'appointment',number='AP-'+secrets.token_hex(4).upper(),patient_id=pid,doctor_id=did,clinic_id=cid,room_id=rid,service_id=sid,stage_id=stage_id,starts=start,ends=end,occupied_until=occupied,status='confirmed' if confirm else 'requested',reason=d.s('reason'),channel=d.choice('channel',['电话','微信','网页','现场','转诊'],'网页' if u['role']=='patient' else '电话'),replaces=replaces,created_by=u['id'],created_at=cfg.stamp())
    c.execute('INSERT OR IGNORE INTO patient_clinic VALUES(?,?)',(pid,cid))
    add(c,'appointment_event',appointment_id=aid,action='created',reason=d.s('reason'),actor_id=u['id'],at=cfg.stamp())
    if not confirm:task(c,cfg,'booking','待确认预约','appointment',aid,pid,cid,did)
    if confirm and stage_id:c.execute("UPDATE task SET status='scheduled',version=version+1 WHERE stage_id=? AND kind='recall' AND status='open'",(stage_id,))
    return aid

@command('appointment.request','front,patient','patient_id,clinic_id,doctor_id,service_id,stage_id,starts,minutes,room_id,reason,channel')
def booking_request(c,u,d,cfg):return {'id':make_booking(c,u,d,cfg)}

@command('appointment.confirm','front','id,version,room_id,notice')
def booking_confirm(c,u,d,cfg):
    a=appointment_access(c,u,d.i('id'),cfg);version(a,d.i('version'))
    if a['status']!='requested' or a['starts']<=cfg.stamp():raise Error('只有未来的待确认申请可以确认。',409)
    p=canonical(c,a['patient_id'])
    if not all(p[k] for k in ['birth_date','address','emergency_name','emergency_phone']):raise Error('请先补齐患者基础资料。')
    if a['stage_id']:stage_ready(c,a['stage_id'],a['patient_id'],a['doctor_id'],a['clinic_id'])
    rid=d.i('room_id');occupied=check_slot(c,cfg,a['doctor_id'],a['patient_id'],a['clinic_id'],rid,a['service_id'],a['starts'],a['ends'],a['id'])
    c.execute("UPDATE appointment SET status='confirmed',room_id=?,occupied_until=?,notice=?,version=version+1 WHERE id=?",(rid,occupied,d.s('notice','待通知'),a['id']))
    if a['stage_id']:c.execute("UPDATE task SET status='scheduled',version=version+1 WHERE stage_id=? AND kind='recall' AND status='open'",(a['stage_id'],))
    close_tasks(c,cfg,'appointment',a['id'],'booking');add(c,'appointment_event',appointment_id=a['id'],action='confirmed',reason='资源与前置条件已核对',actor_id=u['id'],at=cfg.stamp());return {'id':a['id']}

@command('appointment.reschedule','front','id,version,patient_id,clinic_id,doctor_id,service_id,stage_id,starts,minutes,room_id,reason,channel,notice')
def reschedule(c,u,d,cfg):
    a=appointment_access(c,u,d.i('id'),cfg);version(a,d.i('version'))
    if a['status']!='confirmed':raise Error('仅已确认且未到诊预约可改约。',409)
    if d.i('patient_id')!=a['patient_id'] or (d.d.get('stage_id') or None)!=a['stage_id']:raise Error('改约不能改变患者或治疗阶段。')
    # No mutation of the old booking occurs until its replacement passes all checks.
    new=make_booking(c,u,d,cfg,a['id'],True)
    c.execute("UPDATE appointment SET status='rescheduled',version=version+1 WHERE id=?",(a['id'],));close_tasks(c,cfg,'appointment',a['id'])
    add(c,'appointment_event',appointment_id=a['id'],action='rescheduled',reason=d.s('reason'),detail=js({'new_id':new}),actor_id=u['id'],at=cfg.stamp());return {'id':new,'old_id':a['id']}

@command('appointment.result','front,patient','id,version,result,reason,notice')
def booking_result(c,u,d,cfg):
    a=appointment_access(c,u,d.i('id'),cfg);version(a,d.i('version'));result=d.choice('result',['cancelled_patient','cancelled_clinic','missed','declined'])
    if u['role']=='patient' and (result!='cancelled_patient' or a['starts']<=cfg.stamp()):raise Error('患者只可取消本人未到诊的未来安排。',403)
    if a['status'] not in ['requested','confirmed']:raise Error('预约已进入接诊或已经处理。',409)
    if result=='missed':
        if a['status']!='confirmed' or a['arrived'] or datetime.fromisoformat(a['ends'])+timedelta(minutes=setting(c,'missed_grace',15,cfg))>cfg.now():raise Error('预约尚未达到核实爽约条件。',409)
    if result=='declined' and a['status']!='requested':raise Error('只能退回待确认申请。')
    c.execute('UPDATE appointment SET status=?,notice=?,version=version+1 WHERE id=?',(result,d.s('notice','已登记处理结果'),a['id']))
    if a['stage_id']:c.execute("UPDATE task SET status='open',version=version+1 WHERE stage_id=? AND kind='recall' AND status='scheduled'",(a['stage_id'],))
    close_tasks(c,cfg,'appointment',a['id']);add(c,'appointment_event',appointment_id=a['id'],action=result,reason=d.s('reason'),actor_id=u['id'],at=cfg.stamp());return {'id':a['id']}

@command('appointment.arrive','front','id,version')
def arrive(c,u,d,cfg):
    a=appointment_access(c,u,d.i('id'),cfg);version(a,d.i('version'))
    if a['status']!='confirmed' or a['starts'][:10]!=cfg.today():raise Error('仅预约当天的已确认安排可以签到。',409)
    c.execute("UPDATE appointment SET status='arrived',arrived=1,arrived_at=?,version=version+1 WHERE id=?",(cfg.stamp(),a['id']))
    vid=add(c,'visit',appointment_id=a['id'],patient_id=a['patient_id'],doctor_id=a['doctor_id'],clinic_id=a['clinic_id'],stage_id=a['stage_id'],arrived_at=cfg.stamp())
    add(c,'appointment_event',appointment_id=a['id'],action='arrived',reason='已核对身份和本次安排',actor_id=u['id'],at=cfg.stamp());return {'id':a['id'],'visit_id':vid}

@command('appointment.walkin','front','patient_id,clinic_id,doctor_id,service_id,room_id,minutes,reason')
def walkin(c,u,d,cfg):
    pid=d.i('patient_id');patient_access(c,u,pid,cfg);cid=d.i('clinic_id');clinic_scope(u,cid);did=d.i('doctor_id');rid=d.i('room_id');sid=d.i('service_id')
    start=cfg.stamp();end=(cfg.now()+timedelta(minutes=d.i('minutes',30,minimum=5,maximum=240))).strftime('%Y-%m-%d %H:%M:%S');occupied=check_slot(c,cfg,did,pid,cid,rid,sid,start,end)
    aid=add(c,'appointment',number='AP-'+secrets.token_hex(4).upper(),patient_id=pid,doctor_id=did,clinic_id=cid,room_id=rid,service_id=sid,starts=start,ends=end,occupied_until=occupied,status='arrived',reason=d.s('reason'),channel='现场',arrived=1,arrived_at=start,created_by=u['id'],created_at=start)
    c.execute('INSERT OR IGNORE INTO patient_clinic VALUES(?,?)',(pid,cid));vid=add(c,'visit',appointment_id=aid,patient_id=pid,doctor_id=did,clinic_id=cid,arrived_at=start);return {'id':aid,'visit_id':vid}


def stage_lineage(c,sid):
    ids=[]
    while sid:
        if sid in ids:raise Error('阶段引用异常。')
        ids.append(sid);s=one(c,'SELECT predecessor_id FROM stage WHERE id=?',(sid,));sid=s['predecessor_id']
    return ids

def completed_items(c,sid):
    ids=stage_lineage(c,sid);marks=','.join('?'*len(ids))
    r=rows(c,f'SELECT t.service_id,t.tooth,SUM(t.quantity_milli) AS quantity_milli FROM treatment t JOIN visit v ON v.id=t.visit_id WHERE v.stage_id IN({marks}) AND v.confirmed_at IS NOT NULL AND t.revision=v.revision GROUP BY t.service_id,t.tooth',ids)
    return {(x['service_id'],x['tooth']):x['quantity_milli'] for x in r}

def stage_complete(c,cfg,sid):
    s=one(c,'SELECT * FROM stage WHERE id=?',(sid,));planned=rows(c,'SELECT * FROM planned_item WHERE stage_id=?',(sid,));done=completed_items(c,sid);required={}
    for x in planned:required[(x['service_id'],x['tooth'])]=required.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
    complete=bool(required) and all(done.get(k,0)>=v for k,v in required.items())
    if complete:
        c.execute("UPDATE stage SET status='done',completed_at=?,version=version+1 WHERE id=?",(cfg.stamp(),sid));c.execute("UPDATE task SET status='closed',closed_at=?,result='阶段实际治疗已完成',version=version+1 WHERE stage_id=? AND kind='recall' AND status NOT IN('closed','terminated')",(cfg.stamp(),sid))
        for lab in rows(c,"SELECT id FROM lab_order WHERE stage_id=? AND status='ready'",(sid,)):
            c.execute("UPDATE lab_order SET status='used',version=version+1 WHERE id=?",(lab['id'],))
        remaining=one(c,"SELECT * FROM stage WHERE version_id=? AND status='planned' ORDER BY position LIMIT 1",(s['version_id'],),False)
        p=one(c,'SELECT * FROM plan WHERE id=?',(s['plan_id'],))
        pv=one(c,'SELECT * FROM plan_version WHERE id=?',(s['version_id'],))
        if pv['number']!=p['current_version'] or pv['status']!='accepted':return complete
        if remaining:task(c,cfg,'recall','安排下一阶段复诊','stage',remaining['id'],p['patient_id'],remaining['clinic_id'],remaining['doctor_id'],remaining['id'],due_date=remaining['due_date'])
        else:c.execute("UPDATE plan SET status='completed',version=version+1 WHERE id=?",(s['plan_id'],))
    return complete

def reconcile_stage_lineage(c,cfg,sid):
    pending=[sid];seen=set()
    while pending:
        current=pending.pop(0)
        if current in seen:continue
        seen.add(current);pending.extend(x['id'] for x in rows(c,'SELECT id FROM stage WHERE predecessor_id=?',(current,)))
        s=one(c,'SELECT * FROM stage WHERE id=?',(current,));p=one(c,'SELECT * FROM plan WHERE id=?',(s['plan_id'],));required={}
        for x in rows(c,'SELECT * FROM planned_item WHERE stage_id=?',(current,)):required[(x['service_id'],x['tooth'])]=required.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
        done=completed_items(c,current)
        if any(done.get(k,0)<q for k,q in required.items()):
            c.execute("UPDATE stage SET status='planned',completed_at=NULL,version=version+1 WHERE id=?",(current,))
            pv=one(c,'SELECT * FROM plan_version WHERE id=?',(s['version_id'],))
            if pv['number']==p['current_version']:
                c.execute("UPDATE plan SET status=CASE WHEN status='completed' THEN 'active' ELSE status END,version=version+1 WHERE id=?",(p['id'],))
                task(c,cfg,'clinical_review','临床更正影响当前疗程，请复核后续安排','stage',current,p['patient_id'],s['clinic_id'],s['doctor_id'],current)
                for a in rows(c,"SELECT a.* FROM appointment a JOIN stage s2 ON s2.id=a.stage_id WHERE s2.version_id=? AND s2.position>=? AND a.status IN('requested','confirmed')",(s['version_id'],s['position'])):task(c,cfg,'coordination','前置治疗更正，请协调后续预约','appointment',a['id'],a['patient_id'],a['clinic_id'],a['doctor_id'],a['stage_id'])
        else:stage_complete(c,cfg,current)


def publish_plan(c,u,d,cfg,old=None):
    pid=old['patient_id'] if old else d.i('patient_id');patient_access(c,u,pid,cfg);cid=old['clinic_id'] if old else d.i('clinic_id');clinic_scope(u,cid)
    stage_data=d.arr('stages',minimum=1,maximum=12);lines=[];total=0;previous='';source_ids=[]
    for pos,item in enumerate(stage_data,1):
        if not isinstance(item,dict) or set(item)-{'title','due_date','needs_lab','items','source_stage_id','doctor_id','clinic_id'}:raise Error('阶段信息包含非法字段。')
        sd=Data(item);due=sd.date('due_date');source=sd.d.get('source_stage_id') or None
        if previous and due<previous:raise Error('阶段日期应按先后顺序排列。')
        previous=due;stage_doctor=sd.i('doctor_id',old['doctor_id'] if old else u['doctor_id']);stage_clinic=sd.i('clinic_id',cid);clinic_scope(u,stage_clinic)
        if stage_doctor!=u['doctor_id'] and not old:raise Error('先由本人制定方案，后续通过转诊交接负责医生。')
        items=[treatment_line(c,x,stage_clinic,cfg.today()) for x in sd.arr('items',minimum=1,maximum=30)]
        if source:
            if not old:raise Error('新方案不能引用其他方案阶段。')
            src=one(c,'SELECT s.* FROM stage s JOIN plan_version pv ON pv.id=s.version_id WHERE s.id=? AND s.plan_id=? AND pv.number=?',(source,old['id'],old['current_version']))
            if source in source_ids:raise Error('一个历史阶段不能复制成两份。')
            source_ids.append(source)
            if c.execute("SELECT 1 FROM appointment WHERE stage_id=? AND status IN('requested','confirmed','arrived')",(source,)).fetchone():raise Error('阶段仍有有效安排，请先协调后再变更。',409)
            consumed=completed_items(c,source);wanted={}
            for x in items:wanted[(x['service_id'],x['tooth'])]=wanted.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
            if any(wanted.get(k,0)<v for k,v in consumed.items()):raise Error('新版本不能减少已经执行的治疗数量。')
            for x in items:
                prior=one(c,'SELECT * FROM planned_item WHERE stage_id=? AND service_id=? AND tooth=?',(source,x['service_id'],x['tooth']),False)
                if prior:x.update(unit_cents=prior['unit_cents'],label=prior['label'],unit=prior['unit'],total_cents=line_amount(x['quantity_milli'],prior['unit_cents']))
        total+=sum(x['total_cents'] for x in items);lines.append((pos,sd.s('title'),due,sd.b('needs_lab'),items,source,stage_doctor,stage_clinic))
    if old:
        version(old,d.i('version'));planid=old['id'];number=old['current_version']+1
        # Completed or partly performed stages must retain lineage in the new plan.
        for s in rows(c,'SELECT s.* FROM stage s JOIN plan_version pv ON pv.id=s.version_id WHERE s.plan_id=? AND pv.number=?',(planid,old['current_version'])):
            if completed_items(c,s['id']) and s['id'] not in source_ids:raise Error('新版本必须保留已执行阶段的历史关联。')
            if c.execute("SELECT 1 FROM appointment WHERE stage_id=? AND status IN('requested','confirmed','arrived')",(s['id'],)).fetchone():raise Error('请先协调旧版本有效预约。',409)
        c.execute("UPDATE plan_version SET status='superseded' WHERE plan_id=? AND number=?",(planid,old['current_version']));c.execute("UPDATE plan SET current_version=?,status='awaiting',title=?,version=version+1 WHERE id=?",(number,d.s('title'),planid))
    else:number=1;planid=add(c,'plan',patient_id=pid,doctor_id=u['doctor_id'],clinic_id=cid,title=d.s('title'),status='awaiting',created_at=cfg.stamp())
    expires=(cfg.now().date()+timedelta(days=setting(c,'quote_days',14,cfg))).isoformat()
    pvid=add(c,'plan_version',plan_id=planid,number=number,goal=d.s('goal'),explanation=d.s('explanation','',minimum=0),expires_on=expires,quote_cents=total,created_at=cfg.stamp(),reason=d.s('reason','初次制定'))
    if not old and d.d.get('alternative_group'):add(c,'plan_choice',plan_id=planid,patient_id=pid,group_name=d.s('alternative_group',maximum=80))
    for pos,title,due,needs_lab,items,source,did,stage_cid in lines:
        stageid=add(c,'stage',plan_id=planid,version_id=pvid,predecessor_id=source,position=pos,title=title,doctor_id=did,clinic_id=stage_cid,due_date=due,needs_lab=int(needs_lab))
        for x in items:add(c,'planned_item',stage_id=stageid,**{k:x[k] for k in ['service_id','tooth','quantity_milli','unit_cents','label','unit']})
        if source:
            prior=one(c,'SELECT * FROM stage WHERE id=?',(source,))
            done=completed_items(c,source);required={}
            for x in items:required[(x['service_id'],x['tooth'])]=required.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
            if required and all(done.get(k,0)>=v for k,v in required.items()):c.execute("UPDATE stage SET status='done',completed_at=? WHERE id=?",(prior['completed_at'],stageid))
    return {'id':planid,'plan_version_id':pvid}

@command('plan.publish','doctor','patient_id,clinic_id,title,goal,explanation,stages,reason,alternative_group')
def plan_publish(c,u,d,cfg):return publish_plan(c,u,d,cfg)

@command('plan.revise','doctor','id,version,title,goal,explanation,stages,reason')
def plan_revise(c,u,d,cfg):
    old=plan_access(c,u,d.i('id'),cfg,True)
    if old['status'] in ['completed','stopped']:raise Error('完成或中止疗程不直接改写，请建立新的计划。')
    return publish_plan(c,u,d,cfg,old)

@command('plan.decide','patient,front','id,version,plan_version_id,decision,method,reference')
def plan_decide(c,u,d,cfg):
    p=plan_access(c,u,d.i('id'),cfg);version(p,d.i('version'));pv=one(c,"SELECT * FROM plan_version WHERE id=? AND plan_id=? AND number=? AND status='published'",(d.i('plan_version_id'),p['id'],p['current_version']))
    if pv['expires_on']<cfg.today():raise Error('方案接受期限已过，请联系医生重新评估报价。',409)
    decision=d.choice('decision',['accepted','deferred','rejected']);method=d.choice('method',['患者网页确认','微信小程序确认','纸质文书登记','现场见证'])
    group=one(c,'SELECT * FROM plan_choice WHERE plan_id=?',(p['id'],),False)
    if decision=='accepted' and group:
        if c.execute("SELECT 1 FROM plan p JOIN plan_choice g ON g.plan_id=p.id WHERE g.patient_id=? AND g.group_name=? AND p.id<>? AND p.status IN('active','paused','completed')",(p['patient_id'],group['group_name'],p['id'])).fetchone():raise Error('同组互斥方案已有已接受版本，请先由医生核实并中止原方案。',409)
    if u['role']=='front' and method in ['患者网页确认','微信小程序确认']:raise Error('前台只能登记线下文书或见证，不冒充患者在线确认。')
    if u['role']=='patient' and method not in ['患者网页确认','微信小程序确认']:raise Error('患者入口请选择本人网页或微信小程序确认。')
    add(c,'consent',plan_version_id=pv['id'],decision=decision,subject_patient_id=p['patient_id'],actor_id=u['id'],method=method,reference=d.s('reference'),at=cfg.stamp())
    if decision!='deferred':c.execute('UPDATE plan_version SET status=? WHERE id=?',('accepted' if decision=='accepted' else 'rejected',pv['id']));c.execute('UPDATE plan SET status=?,version=version+1 WHERE id=?',('active' if decision=='accepted' else 'declined',p['id']))
    if decision=='accepted':
        first=one(c,"SELECT * FROM stage WHERE version_id=? AND status='planned' ORDER BY position LIMIT 1",(pv['id'],),False)
        if first:task(c,cfg,'recall','安排已接受方案的下一阶段','stage',first['id'],p['patient_id'],first['clinic_id'],first['doctor_id'],first['id'],due_date=first['due_date'])
        else:c.execute("UPDATE plan SET status='completed' WHERE id=?",(p['id'],))
    return {'id':p['id'],'decision':decision}

@command('plan.state','doctor','id,version,state,reason')
def plan_state(c,u,d,cfg):
    p=plan_access(c,u,d.i('id'),cfg,True);version(p,d.i('version'));state=d.choice('state',['paused','active','stopped'])
    if p['status'] not in ['active','paused']:raise Error('该疗程不能办理暂停或恢复。',409)
    if state=='active' and not c.execute("SELECT 1 FROM plan_version WHERE plan_id=? AND number=? AND status='accepted'",(p['id'],p['current_version'])).fetchone():raise Error('当前版本尚未获患者接受。')
    c.execute('UPDATE plan SET status=?,version=version+1 WHERE id=?',(state,p['id']));add(c,'plan_event',plan_id=p['id'],action=state,reason=d.s('reason'),actor_id=u['id'],at=cfg.stamp())
    if state!='active':
        for a in rows(c,"SELECT a.* FROM appointment a JOIN stage s ON s.id=a.stage_id WHERE s.plan_id=? AND a.status IN('requested','confirmed')",(p['id'],)):task(c,cfg,'coordination','疗程暂停/中止，请协调原预约','appointment',a['id'],p['patient_id'],a['clinic_id'],a['doctor_id'])
    if state=='stopped':task(c,cfg,'balance_review','疗程中止：核对未使用预收及加工责任','plan',p['id'],p['patient_id'],p['clinic_id'],p['doctor_id'])
    if state=='stopped':c.execute("UPDATE task SET status='terminated',closed_at=?,result=?,version=version+1 WHERE kind='recall' AND stage_id IN(SELECT id FROM stage WHERE plan_id=?) AND status NOT IN('closed','terminated')",(cfg.stamp(),'负责医生中止疗程：'+d.s('reason'),p['id']))
    return {'id':p['id']}

@command('transfer.request','doctor','stage_id,to_doctor_id,to_clinic_id,summary')
def transfer_request(c,u,d,cfg):
    s=one(c,'SELECT * FROM stage WHERE id=?',(d.i('stage_id'),));p=plan_access(c,u,s['plan_id'],cfg)
    if s['doctor_id']!=u['doctor_id'] or s['status']!='planned':raise Error('只能转交本人负责的未完成阶段。',403)
    did=d.i('to_doctor_id');cid=d.i('to_clinic_id');one(c,'SELECT id FROM doctor WHERE id=? AND active=1',(did,));one(c,'SELECT id FROM clinic WHERE id=? AND active=1',(cid,))
    if did==s['doctor_id'] and cid==s['clinic_id']:raise Error('转诊目标与原安排相同。')
    if c.execute("SELECT 1 FROM transfer WHERE stage_id=? AND status='pending'",(s['id'],)).fetchone():raise Error('已有待接收转诊。',409)
    tid=add(c,'transfer',stage_id=s['id'],from_doctor_id=s['doctor_id'],to_doctor_id=did,to_clinic_id=cid,summary=d.s('summary'),actor_id=u['id'],at=cfg.stamp())
    task(c,cfg,'transfer','待确认接收转诊','transfer',tid,p['patient_id'],cid,did,s['id']);return {'id':tid}

@command('transfer.decide','doctor','id,accept,response')
def transfer_decide(c,u,d,cfg):
    t=one(c,"SELECT * FROM transfer WHERE id=? AND status='pending'",(d.i('id'),));clinic_scope(u,t['to_clinic_id'])
    if t['to_doctor_id']!=u['doctor_id']:raise Error('只能处理发送给本人的转诊。',403)
    s=one(c,'SELECT * FROM stage WHERE id=?',(t['stage_id'],));p=one(c,'SELECT * FROM plan WHERE id=?',(s['plan_id'],))
    if d.b('accept'):
        pv=one(c,'SELECT number,status FROM plan_version WHERE id=?',(s['version_id'],))
        if s['status']!='planned' or p['status']!='active' or pv['number']!=p['current_version'] or pv['status']!='accepted':raise Error('原方案阶段已变化，请重新发起转诊。',409)
        for x in rows(c,'SELECT service_id FROM planned_item WHERE stage_id=?',(s['id'],)):clinician_ok(c,t['to_doctor_id'],x['service_id'],max(cfg.today(),s['due_date']))
        if c.execute("SELECT 1 FROM appointment WHERE stage_id=? AND status IN('requested','confirmed','arrived')",(s['id'],)).fetchone():raise Error('先协调旧预约再接收转诊。',409)
        c.execute('UPDATE stage SET doctor_id=?,clinic_id=?,version=version+1 WHERE id=?',(t['to_doctor_id'],t['to_clinic_id'],s['id']));c.execute('INSERT OR IGNORE INTO patient_clinic VALUES(?,?)',(p['patient_id'],t['to_clinic_id']))
        c.execute("UPDATE task SET doctor_id=?,clinic_id=?,owner_id=?,version=version+1 WHERE stage_id=? AND status NOT IN('closed','terminated')",(u['doctor_id'],t['to_clinic_id'],u['id'],s['id']))
    c.execute('UPDATE transfer SET status=?,response=? WHERE id=?',('accepted' if d.b('accept') else 'rejected',d.s('response'),t['id']));close_tasks(c,cfg,'transfer',t['id']);return {'id':t['id']}

@command('visit.start','doctor','id,version,allergy_confirmed')
def visit_start(c,u,d,cfg):
    v=visit_access(c,u,d.i('id'),cfg,True);version(v,d.i('version'))
    if v['status'] not in ['waiting','active']:raise Error('该就诊不能重新开始。',409)
    p=canonical(c,v['patient_id'])
    if not d.b('allergy_confirmed') or not p['allergy_status'].startswith('verified'):raise Error('请先核实患者身份和过敏状态。')
    if v['stage_id']:stage_ready(c,v['stage_id'],v['patient_id'],v['doctor_id'],v['clinic_id'])
    c.execute("UPDATE visit SET status='active',started_at=COALESCE(started_at,?),allergy_checked=1,version=version+1 WHERE id=?",(cfg.stamp(),v['id']));return {'id':v['id']}

@command('visit.draft','doctor','id,version,items,note,guidance,additional_consent')
def visit_draft(c,u,d,cfg):
    v=visit_access(c,u,d.i('id'),cfg,True);version(v,d.i('version'))
    if v['status']!='active':raise Error('请先开始接诊；已确认内容走更正流程。',409)
    lines=[treatment_line(c,x,v['clinic_id'],cfg.today()) for x in d.arr('items',maximum=30)]
    for x in lines:clinician_ok(c,u['doctor_id'],x['service_id'],cfg.today())
    if v['stage_id']:
        expected={(x['service_id'],x['tooth']):x['quantity_milli'] for x in rows(c,'SELECT * FROM planned_item WHERE stage_id=?',(v['stage_id'],))}
        totals={}
        for x in lines:totals[(x['service_id'],x['tooth'])]=totals.get((x['service_id'],x['tooth']),0)+x['quantity_milli']
        extra=any(q>expected.get(k,0) for k,q in totals.items())
    else:
        appointment=one(c,'SELECT service_id FROM appointment WHERE id=?',(v['appointment_id'],),False) if v['appointment_id'] else None
        extra=bool(appointment and any(x['service_id']!=appointment['service_id'] for x in lines))
    consent=d.s('additional_consent','',minimum=0)
    if extra and not consent:raise Error('新增或增加治疗项目须登记患者沟通与同意依据，并核对是否需要延长资源占用。')
    if consent:add(c,'visit_event',visit_id=v['id'],action='additional_treatment',reason='诊中新增/增加治疗项目沟通',consent=consent,actor_id=u['id'],at=cfg.stamp())
    # Honor accepted, still-applicable planned prices even when the catalog later changes.
    if v['stage_id']:
        for x in lines:
            planned=one(c,'SELECT * FROM planned_item WHERE stage_id=? AND service_id=? AND tooth=?',(v['stage_id'],x['service_id'],x['tooth']),False)
            if planned:x.update(unit_cents=planned['unit_cents'],label=planned['label'],unit=planned['unit'],total_cents=line_amount(x['quantity_milli'],planned['unit_cents']))
    c.execute('INSERT INTO draft VALUES(?,?,?,?,?) ON CONFLICT(visit_id) DO UPDATE SET items=excluded.items,note=excluded.note,guidance=excluded.guidance,version=excluded.version',(v['id'],js(lines),d.s('note'),d.s('guidance','',minimum=0),v['version']+1))
    c.execute('UPDATE visit SET version=version+1 WHERE id=?',(v['id'],));return {'id':v['id']}

@command('visit.confirm','doctor','id,version,ended_at,followup_date,stop_reason')
def visit_confirm(c,u,d,cfg):
    v=visit_access(c,u,d.i('id'),cfg,True);version(v,d.i('version'))
    if v['status']!='active' or not v['allergy_checked']:raise Error('请核实本次接诊及过敏资料后确认。',409)
    dr=one(c,'SELECT * FROM draft WHERE visit_id=?',(v['id'],));end=d.ts('ended_at')
    if end<v['started_at'] or end>cfg.stamp():raise Error('实际结束时间须在接诊开始与当前时间之间。')
    lines=json.loads(dr['items']);revision=v['revision']+1
    for x in lines:clinician_ok(c,u['doctor_id'],x['service_id'],end)
    for x in lines:add(c,'treatment',visit_id=v['id'],revision=revision,at=end,**x)
    add(c,'clinical_revision',visit_id=v['id'],number=revision,note=dr['note'],guidance=dr['guidance'],reason=d.s('stop_reason','首次确认',minimum=0) or '首次确认',actor_id=u['id'],at=cfg.stamp())
    c.execute("UPDATE visit SET status='confirmed',ended_at=?,confirmed_at=?,note=?,guidance=?,revision=?,version=version+1 WHERE id=?",(end,cfg.stamp(),dr['note'],dr['guidance'],revision,v['id']))
    if v['appointment_id']:c.execute("UPDATE appointment SET status='completed',version=version+1 WHERE id=?",(v['appointment_id'],))
    task(c,cfg,'billing','待核对并出具结算单','visit',v['id'],v['patient_id'],v['clinic_id'],v['doctor_id'],v['stage_id'],v['id'])
    complete=stage_complete(c,cfg,v['stage_id']) if v['stage_id'] else False
    if d.d.get('followup_date'):
        due=d.date('followup_date')
        if due<cfg.today():raise Error('随访日期不能早于今天。')
        task(c,cfg,'followup','诊后随访','visit',v['id'],v['patient_id'],v['clinic_id'],v['doctor_id'],v['stage_id'],v['id'],due_date=due)
    return {'id':v['id'],'stage_completed':complete}

@command('visit.amend','doctor','id,version,items,note,guidance,reason')
def visit_amend(c,u,d,cfg):
    v=visit_access(c,u,d.i('id'),cfg,True);version(v,d.i('version'))
    if not v['confirmed_at']:raise Error('未确认内容请直接维护草稿。')
    lines=[treatment_line(c,x,v['clinic_id'],v['ended_at']) for x in d.arr('items',maximum=30)]
    old=rows(c,'SELECT * FROM treatment WHERE visit_id=? AND revision=?',(v['id'],v['revision']))
    for x in lines:
        prior=next((t for t in old if t['service_id']==x['service_id'] and t['tooth']==x['tooth']),None)
        if prior:x.update(unit_cents=prior['unit_cents'],label=prior['label'],unit=prior['unit'],total_cents=line_amount(x['quantity_milli'],prior['unit_cents']))
    payload={'visit_version':v['version'],'lines':lines,'note':d.s('note'),'guidance':d.s('guidance','',minimum=0)}
    aid=add(c,'approval',kind='clinical',target_id=v['id'],clinic_id=v['clinic_id'],patient_id=v['patient_id'],reason=d.s('reason'),payload=js(payload),requested_by=u['id'],at=cfg.stamp());return {'id':aid}

@command('lab.create','doctor','stage_id,partner_id,tooth,instructions,due_date,quoted_cents')
def lab_create(c,u,d,cfg):
    s=one(c,'SELECT * FROM stage WHERE id=?',(d.i('stage_id'),));p=plan_access(c,u,s['plan_id'],cfg)
    if s['doctor_id']!=u['doctor_id'] or p['status']!='active' or s['status']!='planned':raise Error('只有负责医生可为生效未完成阶段委托加工。',403)
    pv=one(c,'SELECT * FROM plan_version WHERE id=?',(s['version_id'],))
    if pv['number']!=p['current_version'] or pv['status']!='accepted':raise Error('方案尚未获患者接受。')
    if c.execute("SELECT 1 FROM lab_order WHERE stage_id=? AND status<>'cancelled'",(s['id'],)).fetchone():raise Error('该阶段已有有效加工单，请查看或办理返工。',409)
    partner=d.i('partner_id');one(c,'SELECT id FROM lab_partner WHERE id=? AND active=1',(partner,));tooth=d.s('tooth',maximum=3)
    if not re.fullmatch(r'[1-4][1-8]|[5-8][1-5]',tooth):raise Error('加工单请填写有效牙位。')
    due=d.date('due_date')
    if due<cfg.today():raise Error('交期不能早于今天。')
    lid=add(c,'lab_order',number='LAB-'+secrets.token_hex(4).upper(),stage_id=s['id'],patient_id=p['patient_id'],clinic_id=s['clinic_id'],doctor_id=s['doctor_id'],partner_id=partner,tooth=tooth,instructions=d.s('instructions'),due_date=due,quoted_cents=d.i('quoted_cents',minimum=0,maximum=10000000),created_at=cfg.stamp())
    c.execute('UPDATE stage SET needs_lab=1,version=version+1 WHERE id=?',(s['id'],));return {'id':lid}

@command('lab.transition','lab,nurse,doctor','id,version,action,note')
def lab_transition(c,u,d,cfg):
    return advance_lab(c,u,d,cfg)

@command('lab.report','front,manager','id,version,action,note,source_reference')
def report_lab(c,u,d,cfg):
    d.s('source_reference',maximum=500)
    if d.choice('action',['accept','make','ship','delay']) not in ['accept','make','ship','delay']:raise Error('只能代登记加工机构的进度反馈。')
    return advance_lab(c,u,d,cfg,reported=True)

def advance_lab(c,u,d,cfg,reported=False):
    x=one(c,'SELECT * FROM lab_order WHERE id=?',(d.i('id'),));version(x,d.i('version'));act=d.choice('action',['accept','make','ship','receive','approve','rework','cancel','delay']);note=d.s('note')
    if u['role']=='lab':
        if x['partner_id']!=u['lab_id']:raise Error('无权访问其他机构委托。',404)
        if act not in ['accept','make','ship','delay']:raise Error('加工机构不能代门诊验收或取消。',403)
    else:clinic_scope(u,x['clinic_id'])
    transitions={'accept':(['submitted'],'accepted',['lab']),'make':(['accepted','rework'],'making',['lab']),'ship':(['making'],'shipped',['lab']),'receive':(['shipped'],'received',['nurse','doctor']),'approve':(['received'],'ready',['doctor']),'rework':(['received','ready'],'rework',['doctor']),'cancel':(['submitted','accepted','making','shipped','received','ready','rework'],'cancelled',['doctor'])}
    if act=='delay':
        if x['status'] in ['used','cancelled']:raise Error('已终结加工单不能标记延期。')
        task(c,cfg,'lab_delay','加工延期：协调关联预约','lab',x['id'],x['patient_id'],x['clinic_id'],x['doctor_id'],x['stage_id'],due_date=cfg.today());new=x['status']
    else:
        old,new,roles=transitions[act]
        if not reported:need(u,*roles)
        if x['status'] not in old:raise Error('加工单当前状态不允许此操作。',409)
        if u['role']=='doctor' and u['doctor_id']!=x['doctor_id']:raise Error('只有负责医生可以核实加工结果。',403)
    batch=x['batch']+(act=='rework');c.execute('UPDATE lab_order SET status=?,batch=?,version=version+1 WHERE id=?',(new,batch,x['id']))
    add(c,'lab_event',order_id=x['id'],action=act,note=note,batch=batch,actor_id=u['id'],at=cfg.stamp(),source='staff_report' if reported else 'direct',source_reference=d.s('source_reference') if reported else '')
    if act in ['rework','cancel']:
        task(c,cfg,'coordination','加工状态变化，请协调预约与成本','lab',x['id'],x['patient_id'],x['clinic_id'],x['doctor_id'],x['stage_id'])
    if act=='approve':close_tasks(c,cfg,'lab',x['id'],'lab_delay')
    return {'id':x['id'],'status':new}

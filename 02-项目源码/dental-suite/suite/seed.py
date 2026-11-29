from .core import *


def seed(c,cfg):
    today=cfg.now().date();now=cfg.stamp();past=today-timedelta(days=2);q=quarter(cfg.today())
    c.execute("INSERT INTO meta VALUES('schema_version','1')");c.execute("INSERT INTO meta VALUES('demo',?)",('1' if cfg.demo else '0',))
    names=['云栖口腔 · 湖畔门诊','云栖口腔 · 城南门诊','云栖口腔 · 北苑门诊'] if cfg.demo else ['总部门诊']
    for i,name in enumerate(names,1):
        add(c,'clinic',id=i,name=name,address=f'课程演示地址 · {i}号楼',manager='门店负责人',phone='020-80000000',email='clinic@example.test',area=180)
        for n in range(1,4):add(c,'room',clinic_id=i,name=f'{n}号诊室')
    for i,name,title in [(1,'林知衡','综合口腔'),(2,'许静澜','修复与牙体牙髓'),(3,'周明远','综合口腔')]:
        add(c,'doctor',id=i,code=f'D{i:03}',name=name,title=title,birth_date='1985-05-10',expertise=title)
        for cat in ['口腔医学','牙体修复']:add(c,'qualification',doctor_id=i,category=cat,proof='课程合成资质核验记录',valid_from='2025-01-01',valid_until='2030-12-31',status='approved',reviewed_by=1,reason='演示初始化')
    add(c,'lab_partner',id=1,name='臻研义齿加工中心（演示）',contact='课程合成联系人')
    add(c,'lab_partner',id=2,name='澄明加工中心（演示）',contact='课程合成联系人')
    services=[('S001','口腔检查','检查','次',1000,30,0,'口腔医学',8000),('S002','超声洁牙','预防','次',1000,45,0,'口腔医学',20000),('S003','树脂充填','修复','牙',1000,45,1,'口腔医学',30000),('S004','复诊检查','复诊','次',1000,20,0,'口腔医学',6000),('S005','全瓷冠修复','修复','牙',1000,60,1,'牙体修复',180000),('S006','牙面抛光','预防','标准单位',500,15,0,'口腔医学',8000)]
    for i,(code,name,cat,unit,step,minutes,tooth,qual,price) in enumerate(services,1):
        add(c,'service',id=i,code=code,name=name,category=cat,unit=unit,quantity_step=step,minutes=minutes,needs_tooth=tooth,qualification=qual)
        for cid in range(1,len(names)+1):add(c,'price',service_id=i,clinic_id=cid,cents=price,effective_from='2025-01-01')
    for key,value in [('travel_minutes',30),('prepare_minutes',10),('missed_grace',15),('quote_days',14),('backup_hours',1)]:add(c,'setting',key=key,value=js(value),version=1,effective_from='2025-01-01')
    add(c,'account',id=1,username='admin',display_name='系统管理员',password_hash=password_hash(cfg.password),roles=js(['admin']),clinic_ids=js(list(range(1,len(names)+1))))
    add(c,'material',id=1,name='一次性口腔检查包',unit='份');add(c,'material',id=2,name='树脂耗材',unit='标准单位')
    if not cfg.demo:return
    for i,name in enumerate(['林晓','陈静','许明','王敏','李文','赵晨','刘芳','周宁','孙悦','郑宇','黄珊','吴桐'],1):
        add(c,'patient',id=i,number=f'PX-{i:05}',name=name,birth_date=f'199{i%10}-06-12',phone=f'13800000{i:03}',address='课程演示地址',emergency_name='家属',emergency_phone='13900000000',allergy_status='unknown' if i in [2,5] else 'verified_none',allergy_verified_at=now if i not in [2,5] else None,allergy_verified_by=3,created_at=now)
        c.execute('INSERT INTO patient_clinic VALUES(?,?)',(i,1))
        if i%2==0:c.execute('INSERT INTO patient_clinic VALUES(?,?)',(i,2))
    add(c,'allergy',patient_id=2,name='乳胶（患者自述，待核）',noted_at=now,actor_id=2)
    users=[(2,'frontdesk','李珊',['front'],[1,2],None,None,None),(3,'doctor_lin','林知衡',['doctor'],[1,2],1,None,None),(4,'doctor_xu','许静澜',['doctor'],[1,3],2,None,None),(5,'finance','陈宁',['finance'],[1,2,3],None,None,None),(6,'operations','周婉',['operations'],[1,2,3],None,None,None),(7,'manager','何悦',['manager'],[1],None,None,None),(8,'nurse','苏晴',['nurse'],[1],None,None,None),(9,'followup','顾宁',['care'],[1,2],None,None,None),(10,'lab','加工协作员',['lab'],[],None,None,1),(11,'patient_lin','林晓',['patient'],[],None,1,None),(12,'patient_chen','陈静',['patient'],[],None,2,None),(13,'front_south','城南接待',['front'],[2],None,None,None),(14,'doctor_zhou','周明远',['doctor'],[3],3,None,None)]
    for uid, user, label, roles, clinics, did, pid, lid in users:
        # In a public demo the operator provisions each teacher-facing account using account.reset.
        initial_password = secrets.token_urlsafe(32) if cfg.secure else cfg.password
        add(c, 'account', id=uid, username=user, display_name=label,
            password_hash=password_hash(initial_password), roles=js(roles), clinic_ids=js(clinics),
            doctor_id=did, patient_id=pid, lab_id=lid)
    # Daily work in separate clinics; one demo doctor also has an independent future clinic rotation.
    for offset in range(-3,22):
        day=today+timedelta(days=offset)
        for did,cid in [(1,1),(2,1),(3,3)]:
            for start,end in [('09:00','12:00'),('14:00','18:00')]:add(c,'schedule',doctor_id=did,clinic_id=cid,starts=f'{day} {start}:00',ends=f'{day} {end}:00')
    for pid,did,title in [(1,1,'口腔综合诊疗计划'),(2,2,'分阶段修复与复诊'),(4,1,'日常维护与复诊计划')]:
        pl=add(c,'plan',patient_id=pid,doctor_id=did,clinic_id=1,title=title,status='active',created_at=f'{past} 09:00:00')
        pv=add(c,'plan_version',plan_id=pl,number=1,goal='分阶段记录实际治疗，明确每次复诊安排。',explanation='课程合成方案，具体诊疗由负责医生确认。',expires_on=(today+timedelta(days=14)).isoformat(),status='accepted',quote_cents=260000,created_at=f'{past} 09:00:00')
        for pos,(name,sid,tooth,price) in enumerate([('初诊评估',1,'全口',8000),('分阶段诊疗',3,'16',30000),('复诊维护',4,'全口',6000)],1):
            st=add(c,'stage',plan_id=pl,version_id=pv,position=pos,title=name,doctor_id=did,clinic_id=1,due_date=str(past if pos==1 else today+timedelta(days=pos)),status='done' if pos==1 else 'planned',completed_at=f'{past} 10:00:00' if pos==1 else None)
            add(c,'planned_item',stage_id=st,service_id=sid,tooth=tooth,quantity_milli=1000,unit_cents=price,label=services[sid-1][1],unit=services[sid-1][3])
            if pos==2:task(c,cfg,'recall','安排下一阶段复诊','stage',st,pid,1,did,st,owner_id=9,due_date=str(today+timedelta(days=2)))
        add(c,'consent',plan_version_id=pv,decision='accepted',subject_patient_id=pid,actor_id=2,method='纸质文书登记',reference='DEMO-CONSENT-'+str(pl),at=f'{past} 09:10:00')
        actual=sum(x[0] for x in c.execute('SELECT p.quantity_milli*p.unit_cents/1000 FROM planned_item p JOIN stage s ON s.id=p.stage_id WHERE s.plan_id=?',(pl,)));c.execute('UPDATE plan_version SET quote_cents=? WHERE id=?',(int(actual),pv))
    for n,(pid,did,rid,stageid) in enumerate([(1,1,1,1),(2,2,2,4),(4,1,1,7)],1):
        t='09:00' if n<3 else '10:30';end='09:30' if n<3 else '11:00';aid=add(c,'appointment',number=f'DEMO-AP-{n}',patient_id=pid,doctor_id=did,clinic_id=1,room_id=rid,service_id=1,stage_id=stageid,starts=f'{past} {t}:00',ends=f'{past} {end}:00',occupied_until=f'{past} {end}:00',status='completed',reason='初诊评估',channel='电话',arrived=1,arrived_at=f'{past} {t}:00',created_by=2,created_at=now)
        vid=add(c,'visit',appointment_id=aid,patient_id=pid,doctor_id=did,clinic_id=1,stage_id=stageid,arrived_at=f'{past} {t}:00',started_at=f'{past} {t}:00',ended_at=f'{past} {end}:00',confirmed_at=f'{past} {end}:10',status='confirmed',allergy_checked=1,note='课程合成临床记录。',guidance='请按已确认的时间复诊。',revision=1)
        add(c,'treatment',visit_id=vid,revision=1,service_id=1,tooth='全口',quantity_milli=1000,unit_cents=8000,label='口腔检查',unit='次',total_cents=8000,at=f'{past} {end}:00')
        add(c,'clinical_revision',visit_id=vid,number=1,note='课程合成临床记录。',guidance='请按已确认的时间复诊。',reason='首次确认',actor_id=3 if did==1 else 4,at=f'{past} {end}:10')
        iid=issue_invoice(c,cfg,{'id':2},vid)
        pay=add(c,'payment',patient_id=pid,clinic_id=1,invoice_id=iid,kind='receipt',amount_cents=8000,method='微信',reference='DEMO-PAY-'+str(n),status='verified',actor_id=2,verified_by=5,happened_at=f'{past} 11:00:00',verified_at=now)
        add(c,'allocation',payment_id=pay,invoice_id=iid,amount_cents=8000,reason='演示核验收款',actor_id=5,at=now)
        task(c,cfg,'followup','诊后随访','visit',vid,pid,1,did,stageid,vid,owner_id=9)
    arrive_day=today if cfg.now().hour>=10 else today-timedelta(days=1)
    aid=add(c,'appointment',number='DEMO-AP-4',patient_id=5,doctor_id=1,clinic_id=1,room_id=1,service_id=1,starts=f'{arrive_day} 09:00:00',ends=f'{arrive_day} 09:30:00',occupied_until=f'{arrive_day} 09:40:00',status='arrived',reason='希望检查牙齿并讨论后续安排',channel='现场',arrived=1,arrived_at=f'{arrive_day} 08:55:00',created_by=2,created_at=now)
    add(c,'visit',appointment_id=aid,patient_id=5,doctor_id=1,clinic_id=1,arrived_at=f'{arrive_day} 08:55:00')
    for n,pid,did,rid,hour,status in [(5,1,1,1,'10:00','requested'),(6,6,2,2,'14:00','confirmed'),(7,7,1,1,'15:00','confirmed')]:
        day=today+timedelta(days=1);end=(datetime.fromisoformat(f'{day} {hour}')+timedelta(minutes=30)).strftime('%Y-%m-%d %H:%M:%S');occ=(datetime.fromisoformat(end)+timedelta(minutes=10)).strftime('%Y-%m-%d %H:%M:%S')
        aid=add(c,'appointment',number=f'DEMO-AP-{n}',patient_id=pid,doctor_id=did,clinic_id=1,room_id=rid,service_id=1,stage_id=2 if n==5 else None,starts=f'{day} {hour}:00',ends=end,occupied_until=occ,status=status,reason='复诊与方案沟通',channel='网页' if n==5 else '电话',created_by=2,created_at=now)
        if status=='requested':task(c,cfg,'booking','待确认患者预约','appointment',aid,pid,1,did,owner_id=2)
    add(c,'payment',patient_id=1,clinic_id=1,kind='deposit',amount_cents=100000,method='银行卡',reference='DEMO-DEPOSIT-001',status='verified',actor_id=2,verified_by=5,happened_at=now,verified_at=now)
    lid=add(c,'lab_order',number='LAB-DEMO-001',stage_id=5,patient_id=2,clinic_id=1,doctor_id=2,partner_id=1,tooth='16',instructions='课程演示加工委托，需由负责医生验收。',due_date=str(today+timedelta(days=2)),quoted_cents=50000,status='making',created_at=now)
    c.execute('UPDATE stage SET needs_lab=1 WHERE id=5');add(c,'lab_event',order_id=lid,action='make',note='已接单，制作中',batch=1,actor_id=10,at=now)
    add(c,'material_lot',material_id=1,clinic_id=1,lot='DEMO-LOT-01',received_milli=100000,unit_cents=500,reference='DEMO-PO-001',at=now)
    add(c,'cost',clinic_id=1,doctor_id=1,quarter=q,kind='supply',mode='summary',reference='DEMO-COST-01',amount_cents=2000,status='verified',note='演示汇总成本，已核对来源',actor_id=5,verified_by=6,at=now)
    add(c,'cost',clinic_id=1,doctor_id=2,quarter=q,kind='supply',mode='summary',reference='DEMO-COST-02',amount_cents=1500,status='pending',note='演示来源待核，不能视为0',actor_id=5,at=now)
    for pid,did,rid,hour,reason in [(3,2,2,'10:00','初次检查与治疗意向沟通'),(8,2,2,'11:00','日常口腔检查'),(10,1,1,'14:00','洁牙前检查与安排'),(12,1,1,'15:45','复诊维护与指导')]:
        start=f'{today} {hour}:00';end=(datetime.fromisoformat(start)+timedelta(minutes=30)).strftime('%Y-%m-%d %H:%M:%S');occupied=(datetime.fromisoformat(end)+timedelta(minutes=10)).strftime('%Y-%m-%d %H:%M:%S')
        add(c,'appointment',number=f'DEMO-TODAY-{pid}',patient_id=pid,doctor_id=did,clinic_id=1,room_id=rid,service_id=1,starts=start,ends=end,occupied_until=occupied,status='confirmed',reason=reason,channel='电话',notice='课程演示已确认安排',created_by=2,created_at=now)

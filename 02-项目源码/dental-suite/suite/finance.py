from .core import *


def scope_sql(u,column):
    if not u['clinic_ids']:return '0=1',[]
    return column+' IN('+','.join('?'*len(u['clinic_ids']))+')',u['clinic_ids']

def cost_source_valid(c,k):
    if k['source_type']=='material':
        x=one(c,'SELECT m.*,l.unit_cents,l.clinic_id FROM material_use m JOIN material_lot l ON l.id=m.lot_id WHERE m.id=?',(k['source_id'],),False)
        if not x:return False
        back=c.execute("SELECT COALESCE(SUM(quantity_milli),0) FROM material_use WHERE reason LIKE ? AND lot_id=? AND visit_id=?",(f'退回#{x["id"]}:%',x['lot_id'],x['visit_id'])).fetchone()[0]
        return x['clinic_id']==k['clinic_id'] and x['doctor_id']==k['doctor_id'] and k['amount_cents']==line_amount(x['quantity_milli']+back,x['unit_cents'])
    if k['source_type']=='lab':
        x=one(c,'SELECT * FROM lab_order WHERE id=?',(k['source_id'],),False)
        return bool(x and x['status'] in ['ready','used','cancelled'] and x['quoted_cents']==k['amount_cents'] and x['clinic_id']==k['clinic_id'] and x['doctor_id']==k['doctor_id'])
    return True

def quarter_report(c,cfg,u,q):
    end=quarter_end(q);where,args=scope_sql(u,'v.clinic_id');where_cost,cargs=scope_sql(u,'k.clinic_id')
    visits=rows(c,f'SELECT v.id,v.doctor_id,v.clinic_id,v.ended_at,v.confirmed_at,v.revision,i.id AS invoice_id,i.current_version,iv.clinical_revision,iv.total_cents FROM visit v LEFT JOIN invoice i ON i.visit_id=v.id LEFT JOIN invoice_version iv ON iv.invoice_id=i.id AND iv.number=i.current_version WHERE {where} AND v.confirmed_at IS NOT NULL AND v.ended_at>=? AND v.ended_at<?',args+[q,end])
    costs=rows(c,f"SELECT k.* FROM cost k WHERE {where_cost} AND k.quarter=? AND k.status<>'void'",cargs+[q])
    sw,sargs=scope_sql(u,'s.clinic_id')
    pairs={(x['clinic_id'],x['doctor_id']) for x in visits}
    pairs|={(x['clinic_id'],x['doctor_id']) for x in rows(c,f"SELECT DISTINCT s.clinic_id,s.doctor_id FROM schedule s WHERE {sw} AND s.kind='work' AND s.starts>=? AND s.starts<?",sargs+[q,end])}
    pairs|={(x['clinic_id'],x['doctor_id']) for x in costs if x['doctor_id']}
    covs=rows(c,'SELECT * FROM coverage WHERE quarter=?',(q,));pairs|={(x['clinic_id'],x['doctor_id']) for x in covs if x['clinic_id'] in u['clinic_ids']}
    doctors={x['id']:x['name'] for x in rows(c,'SELECT id,name FROM doctor')};clinics={x['id']:x['name'] for x in rows(c,'SELECT id,name FROM clinic')}
    data={p:{'clinic_id':p[0],'clinic_name':clinics[p[0]],'doctor_id':p[1],'doctor_name':doctors[p[1]],'income_cents':0,'supply_cents':0,'operating_cents':0} for p in sorted(pairs)};missing=[]
    for x in visits:
        if not x['invoice_id'] or x['clinical_revision']!=x['revision']:missing.append(f'就诊{x["id"]}尚未按最新诊疗版本出单')
        else:data[(x['clinic_id'],x['doctor_id'])]['income_cents']+=x['total_cents']
    for x in costs:
        if x['status']!='verified':missing.append(f'成本来源{x["reference"]}待核验');continue
        if not cost_source_valid(c,x):missing.append(f'成本来源{x["reference"]}与最新实际业务不一致');continue
        field='operating_cents' if x['kind']=='operating' else 'supply_cents'
        if x['doctor_id']:data[(x['clinic_id'],x['doctor_id'])][field]+=x['amount_cents']
        else:
            shares=rows(c,'SELECT * FROM cost_share WHERE cost_id=? AND version=?',(x['id'],x['version']))
            if sum(t['amount_cents'] for t in shares)!=x['amount_cents']:missing.append(f'费用{x["reference"]}分摊不完整');continue
            current_weights={t['doctor_id']:t['minutes'] for t in rows(c,"SELECT s.doctor_id,SUM(w.minutes) AS minutes FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.clinic_id=? AND w.status='confirmed' AND w.starts>=? AND w.starts<? GROUP BY s.doctor_id",(x['clinic_id'],q,end))}
            if current_weights!={t['doctor_id']:t['basis_minutes'] for t in shares} or c.execute("SELECT 1 FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.clinic_id=? AND w.starts>=? AND w.starts<? AND w.status='pending'",(x['clinic_id'],q,end)).fetchone():missing.append(f'费用{x["reference"]}完整工时依据变化，需重新分摊')
            # A confirmed hour revision invalidates a previously computed allocation basis.
            for sh in shares:
                if x['kind']=='operating':
                    minutes=c.execute("SELECT COALESCE(SUM(w.minutes),0) FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.clinic_id=? AND s.doctor_id=? AND w.status='confirmed' AND w.starts>=? AND w.starts<?",(x['clinic_id'],sh['doctor_id'],q,end)).fetchone()[0]
                    if minutes!=sh['basis_minutes']:missing.append(f'费用{x["reference"]}的工时依据变化，需重新分摊')
                pair=(x['clinic_id'],sh['doctor_id'])
                if pair not in data:data[pair]={'clinic_id':pair[0],'clinic_name':clinics[pair[0]],'doctor_id':pair[1],'doctor_name':doctors[pair[1]],'income_cents':0,'supply_cents':0,'operating_cents':0}
                data[pair][field]+=sh['amount_cents']
    for pair,r in data.items():
        cov=next((x for x in covs if (x['clinic_id'],x['doctor_id'])==pair),None)
        r['coverage']=cov
        if not cov or not all(cov[x] for x in ['income_checked','supply_checked','operating_checked']):missing.append(f'{r["clinic_name"]}/{r["doctor_name"]}来源完整性待核')
        r['net_cents']=r['income_cents']-r['supply_cents']-r['operating_cents']
    active=[x['id'] for x in rows(c,'SELECT id FROM clinic WHERE active=1') if x['id'] in u['clinic_ids']]
    for cid in active:
        if not any(k[0]==cid for k in data) and not c.execute('SELECT 1 FROM quarter_zero_clinic WHERE quarter=? AND clinic_id=?',(q,cid)).fetchone():missing.append(f'{clinics[cid]}本季度无业务范围尚未核实')
    totals={k:sum(x[k] for x in data.values()) for k in ['income_cents','supply_cents','operating_cents','net_cents']};totals['fund_cents']=(max(totals['net_cents'],0)+5)//10
    report={'quarter':q,'end':end,'clinic_ids':sorted(u['clinic_ids']),'doctors':list(data.values()),'totals':totals,'missing':sorted(set(missing)),'visits':visits,'costs':costs,'basis':'实际服务日期的最新已批准应收；资金按发生日期单列；先汇总净额后取10%'}
    report['digest']=digest(js(report));return report


def daily_report(c,cfg,u,cid,day):
    clinic_scope(u,cid);end=(date.fromisoformat(day)+timedelta(days=1)).isoformat()
    receipts=rows(c,'SELECT * FROM payment WHERE clinic_id=? AND happened_at>=? AND happened_at<?',(cid,day,end));refunds=rows(c,"SELECT r.* FROM refund r JOIN payment p ON p.id=r.payment_id WHERE p.clinic_id=? AND r.executed_at>=? AND r.executed_at<? AND r.status='verified'",(cid,day,end))
    invoices=rows(c,'SELECT i.id,iv.total_cents,v.id AS visit_id FROM invoice i JOIN invoice_version iv ON iv.invoice_id=i.id AND iv.number=i.current_version JOIN visit v ON v.id=i.visit_id WHERE v.clinic_id=? AND v.ended_at>=? AND v.ended_at<?',(cid,day,end))
    pending=rows(c,"SELECT v.id FROM visit v LEFT JOIN invoice i ON i.visit_id=v.id LEFT JOIN invoice_version iv ON iv.invoice_id=i.id AND iv.number=i.current_version WHERE v.clinic_id=? AND v.arrived_at>=? AND v.arrived_at<? AND (v.confirmed_at IS NULL OR i.id IS NULL OR iv.clinical_revision<>v.revision)",(cid,day,end))
    report={'clinic_id':cid,'day':day,'treatment_cents':sum(x['total_cents'] for x in invoices),'cash_in_cents':sum(x['amount_cents'] for x in receipts if x['status']=='verified'),'cash_out_cents':sum(x['amount_cents'] for x in refunds),'pending_payments':[x['id'] for x in receipts if x['status']=='pending'],'unfinished_visits':[x['id'] for x in pending],'receipts':receipts,'refunds':refunds,'invoices':invoices}
    report['digest']=digest(js(report));return report


@command('invoice.issue','front','visit_id,reason,public_reason')
def invoice_issue(c,u,d,cfg):
    v=visit_access(c,u,d.i('visit_id'),cfg);iid=issue_invoice(c,cfg,u,v['id'],d.s('reason','核对诊疗后出具'),d.s('public_reason','',minimum=0,maximum=1000));return {'id':iid}

@command('discount.request','front,doctor','visit_id,amount_cents,reason')
def discount_request(c,u,d,cfg):
    v=visit_access(c,u,d.i('visit_id'),cfg)
    if not v['confirmed_at']:raise Error('先确认实际诊疗，再申请对已执行项目减免。')
    amount=d.i('amount_cents');gross=c.execute('SELECT COALESCE(SUM(total_cents),0) FROM treatment WHERE visit_id=? AND revision=?',(v['id'],v['revision'])).fetchone()[0];already=effective_discount(c,v['id'])
    if amount>gross-already:raise Error('减免不得超过现有项目金额。')
    return {'id':add(c,'approval',kind='discount',target_id=v['id'],clinic_id=v['clinic_id'],patient_id=v['patient_id'],reason=d.s('reason'),payload=js({'amount_cents':amount,'revision':v['revision'],'gross_cents':gross}),requested_by=u['id'],at=cfg.stamp())}

@command('payment.record','front','patient_id,clinic_id,invoice_id,kind,amount_cents,method,reference,happened_at')
def payment_record(c,u,d,cfg):
    pid=d.i('patient_id');patient_access(c,u,pid,cfg);cid=d.i('clinic_id');clinic_scope(u,cid);kind=d.choice('kind',['receipt','deposit']);iid=d.d.get('invoice_id') or None
    if kind=='receipt':
        if not iid:raise Error('就诊收款须关联结算单。')
        i=invoice_access(c,u,iid,cfg)
        if i['patient_id']!=pid or i['clinic_id']!=cid:raise Error('收款患者/门店与结算单不一致。')
    elif iid:raise Error('预收款先不关联账单，核验后再抵扣。')
    happened=d.ts('happened_at',cfg.stamp())
    if happened>cfg.stamp():raise Error('到账时间不能在未来。')
    pay=add(c,'payment',patient_id=pid,clinic_id=cid,invoice_id=iid,kind=kind,amount_cents=d.i('amount_cents',maximum=100000000),method=d.choice('method',['现金','微信','支付宝','银行卡']),reference=d.s('reference',maximum=100),actor_id=u['id'],happened_at=happened)
    return {'id':pay}

@command('payment.verify','finance','id,accept,excess_consent,reason')
def payment_verify(c,u,d,cfg):
    p=one(c,'SELECT * FROM payment WHERE id=?',(d.i('id'),));clinic_scope(u,p['clinic_id'])
    if p['status']!='pending':raise Error('这笔资金已核验。',409)
    if d.b('accept'):
        apply=0
        if p['invoice_id']:
            b=invoice_balance(c,p['invoice_id']);apply=min(p['amount_cents'],b['due_cents'])
            if p['amount_cents']>apply and not d.s('excess_consent','',minimum=0):raise Error('金额超出应收，请先登记患者同意转为预收的依据。')
        c.execute("UPDATE payment SET status='verified',verified_by=?,verified_at=? WHERE id=?",(u['id'],cfg.stamp(),p['id']))
        if apply:add(c,'allocation',payment_id=p['id'],invoice_id=p['invoice_id'],amount_cents=apply,reason='核验就诊收款',actor_id=u['id'],at=cfg.stamp())
    else:c.execute("UPDATE payment SET status='rejected',verified_by=?,verified_at=? WHERE id=?",(u['id'],cfg.stamp(),p['id']))
    return {'id':p['id'],'reason':d.s('reason')}

@command('payment.allocate','front','payment_id,invoice_id,amount_cents,consent')
def payment_allocate(c,u,d,cfg):
    p=one(c,'SELECT * FROM payment WHERE id=?',(d.i('payment_id'),));clinic_scope(u,p['clinic_id']);i=invoice_access(c,u,d.i('invoice_id'),cfg);amount=d.i('amount_cents');d.s('consent')
    if p['patient_id']!=i['patient_id']:raise Error('不能把一名患者的资金分配给另一名患者。',403)
    if amount>payment_available(c,p['id']) or amount>invoice_balance(c,i['id'])['due_cents']:raise Error('金额超过可用预收或当前应收余额。',409)
    aid=add(c,'allocation',payment_id=p['id'],invoice_id=i['id'],amount_cents=amount,reason=d.s('consent'),actor_id=u['id'],at=cfg.stamp());return {'id':aid}


def reverse_allocation(c,cfg,u,payment_id,invoice_id,amount,reason):
    remaining=amount
    for a in rows(c,'SELECT * FROM allocation WHERE payment_id=? AND invoice_id=? AND amount_cents>0 ORDER BY id',(payment_id,invoice_id)):
        net=a['amount_cents']+c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM allocation WHERE reverses=?',(a['id'],)).fetchone()[0]
        take=min(max(net,0),remaining)
        if take:add(c,'allocation',payment_id=payment_id,invoice_id=invoice_id,amount_cents=-take,reverses=a['id'],reason=reason,actor_id=u['id'],at=cfg.stamp());remaining-=take
        if not remaining:break
    if remaining:raise Error('可撤销资金分配不足。',409)

def invoice_reserved(c,iid,exclude=0):return c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE invoice_id=? AND id<>? AND status IN('approved','failed')",(iid,exclude)).fetchone()[0]
def refundable(c,payment_id,invoice_id=None,exclude=0):
    p=one(c,'SELECT * FROM payment WHERE id=?',(payment_id,))
    if p['status']!='verified':return 0
    total_left=p['amount_cents']-c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND status='verified'",(payment_id,)).fetchone()[0]-c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND id<>? AND status IN('approved','failed')",(payment_id,exclude)).fetchone()[0]
    if invoice_id:
        allocated=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM allocation WHERE payment_id=? AND invoice_id=?',(payment_id,invoice_id)).fetchone()[0]
        reserved=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND invoice_id=? AND id<>? AND status IN('approved','failed')",(payment_id,invoice_id,exclude)).fetchone()[0]
        return max(0,min(total_left,allocated-reserved,invoice_balance(c,invoice_id)['overpaid_cents']-invoice_reserved(c,invoice_id,exclude)))
    allocated=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM allocation WHERE payment_id=?',(payment_id,)).fetchone()[0]
    used_refunds=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND status='verified'",(payment_id,)).fetchone()[0]
    frozen=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND invoice_id IS NULL AND id<>? AND status IN('approved','failed')",(payment_id,exclude)).fetchone()[0]
    return max(0,min(total_left,p['amount_cents']-allocated-used_refunds-frozen))

@command('payment.release','front,finance','payment_id,invoice_id,amount_cents,consent')
def release_credit(c,u,d,cfg):
    i=invoice_access(c,u,d.i('invoice_id'),cfg);p=one(c,'SELECT * FROM payment WHERE id=?',(d.i('payment_id'),));clinic_scope(u,p['clinic_id']);amount=d.i('amount_cents')
    if p['patient_id']!=i['patient_id'] or amount>refundable(c,p['id'],i['id']):raise Error('可转入预收的多收金额不足或归属不一致。',409)
    reverse_allocation(c,cfg,u,p['id'],i['id'],amount,'患者同意多收转预收：'+d.s('consent'));return {'id':p['id']}

@command('refund.request','front,finance','payment_id,invoice_id,amount_cents,reason')
def refund_request(c,u,d,cfg):
    p=one(c,'SELECT * FROM payment WHERE id=?',(d.i('payment_id'),));clinic_scope(u,p['clinic_id']);patient_access(c,u,p['patient_id'],cfg);iid=d.d.get('invoice_id') or None
    if iid:
        i=invoice_access(c,u,iid,cfg)
        if i['patient_id']!=p['patient_id']:raise Error('退款资金不属于该患者。')
    amount=d.i('amount_cents')
    if amount>refundable(c,p['id'],iid):raise Error('超过未使用预收或已批准更正形成的可退金额。',409)
    return {'id':add(c,'refund',payment_id=p['id'],invoice_id=iid,amount_cents=amount,reason=d.s('reason'),requested_by=u['id'],at=cfg.stamp())}

@command('refund.decide','finance,operations','id,version,accept,reason')
def refund_decide(c,u,d,cfg):
    r=one(c,'SELECT r.*,p.clinic_id FROM refund r JOIN payment p ON p.id=r.payment_id WHERE r.id=?',(d.i('id'),));clinic_scope(u,r['clinic_id']);version(r,d.i('version'))
    if r['requested_by']==u['id']:raise Error('退款申请人不能审批本人申请。',403)
    if r['status'] not in ['pending','failed','approved']:raise Error('退款状态已改变。',409)
    if r['status']=='approved' and d.b('accept'):raise Error('退款已批准，等待执行。',409)
    if d.b('accept') and r['amount_cents']>refundable(c,r['payment_id'],r['invoice_id'],r['id']):raise Error('资金余额变化，当前可退金额不足。',409)
    c.execute('UPDATE refund SET status=?,approved_by=?,version=version+1 WHERE id=?',('approved' if d.b('accept') else 'rejected',u['id'],r['id']));return {'id':r['id'],'reason':d.s('reason')}

@command('refund.execute','finance','id,version,success,reference,reason')
def refund_execute(c,u,d,cfg):
    r=one(c,'SELECT r.*,p.clinic_id FROM refund r JOIN payment p ON p.id=r.payment_id WHERE r.id=?',(d.i('id'),));clinic_scope(u,r['clinic_id']);version(r,d.i('version'))
    if r['status'] not in ['approved','failed']:raise Error('退款尚未批准或已经结束。',409)
    if d.b('success'):
        if r['amount_cents']>refundable(c,r['payment_id'],r['invoice_id'],r['id']):raise Error('原账单或资金已变化，请重新核对后执行。',409)
        ref=d.s('reference',maximum=100)
        if r['invoice_id']:reverse_allocation(c,cfg,u,r['payment_id'],r['invoice_id'],r['amount_cents'],'核验退款：'+ref)
        c.execute("UPDATE refund SET status='verified',reference=?,executed_at=?,version=version+1 WHERE id=?",(ref,cfg.stamp(),r['id']))
    else:c.execute("UPDATE refund SET status='failed',version=version+1 WHERE id=?",(r['id'],))
    return {'id':r['id'],'reason':d.s('reason')}

@command('installment.request','finance,manager','invoice_id,items,consent,reason')
def installment_request(c,u,d,cfg):
    iid=d.i('invoice_id');i=invoice_access(c,u,iid,cfg);b=invoice_balance(c,iid);entries=d.arr('items',minimum=1,maximum=6);items=[]
    for row in entries:
        rd=Data(row);due=rd.date('due_date');amount=rd.i('amount_cents')
        if not cfg.today()<=due<=(cfg.now().date()+timedelta(days=90)).isoformat():raise Error('分期须在今天起90日内。')
        items.append({'due_date':due,'amount_cents':amount})
    if sum(x['amount_cents'] for x in items)!=b['due_cents'] or b['due_cents']<=0:raise Error('分期合计必须等于当前未收余额。')
    return {'id':add(c,'approval',kind='installment',target_id=iid,clinic_id=i['clinic_id'],patient_id=i['patient_id'],reason=d.s('reason'),payload=js({'due_cents':b['due_cents'],'items':items,'consent':d.s('consent')}),requested_by=u['id'],at=cfg.stamp())}

@command('material.receive','doctor,nurse,manager','material_id,clinic_id,lot,quantity_milli,unit_cents,reference')
def material_receive(c,u,d,cfg):
    cid=d.i('clinic_id');clinic_scope(u,cid);mid=d.i('material_id');one(c,'SELECT id FROM material WHERE id=? AND active=1',(mid,))
    return {'id':add(c,'material_lot',material_id=mid,clinic_id=cid,lot=d.s('lot'),received_milli=d.i('quantity_milli'),unit_cents=d.i('unit_cents',minimum=0),reference=d.s('reference'),at=cfg.stamp())}

@command('material.use','doctor,nurse','lot_id,visit_id,doctor_id,quantity_milli,reason,return_use_id')
def material_use(c,u,d,cfg):
    lot=one(c,'SELECT * FROM material_lot WHERE id=?',(d.i('lot_id'),));clinic_scope(u,lot['clinic_id']);vid=d.i('visit_id');v=visit_access(c,u,vid,cfg);did=d.i('doctor_id')
    if did!=v['doctor_id'] or lot['clinic_id']!=v['clinic_id']:raise Error('耗材使用门店和医生须与就诊一致。')
    if u['role']=='doctor' and did!=u['doctor_id']:raise Error('只能记录本人接诊耗材。',403)
    qty=d.i('quantity_milli');oldid=d.d.get('return_use_id')
    if oldid:
        old=one(c,'SELECT * FROM material_use WHERE id=? AND lot_id=? AND visit_id=? AND quantity_milli>0',(oldid,lot['id'],vid))
        returned=-c.execute("SELECT COALESCE(SUM(quantity_milli),0) FROM material_use WHERE lot_id=? AND visit_id=? AND reason LIKE ? AND quantity_milli<0",(lot['id'],vid,f'退回#{oldid}:%')).fetchone()[0]
        if qty>old['quantity_milli']-returned:raise Error('退回量超过原使用量。')
        qty=-qty
    used=c.execute('SELECT COALESCE(SUM(quantity_milli),0) FROM material_use WHERE lot_id=?',(lot['id'],)).fetchone()[0]
    if used+qty>lot['received_milli'] or used+qty<0:raise Error('库存数量不足或退回异常。',409)
    mid=add(c,'material_use',lot_id=lot['id'],visit_id=vid,doctor_id=did,quantity_milli=qty,reason=(f'退回#{oldid}:' if oldid else '')+d.s('reason'),at=cfg.stamp(),actor_id=u['id'])
    if oldid:
        for cost in rows(c,"SELECT * FROM cost WHERE source_type='material' AND source_id=? AND status<>'void'",(oldid,)):
            audit(c,u,'cost.before_return','cost',cost['id'],cost,cfg.stamp())
            net=c.execute("SELECT quantity_milli+(SELECT COALESCE(SUM(quantity_milli),0) FROM material_use WHERE reason LIKE ? AND lot_id=? AND visit_id=?) FROM material_use WHERE id=?",(f'退回#{oldid}:%',lot['id'],vid,oldid)).fetchone()[0]
            c.execute("UPDATE cost SET amount_cents=?,status='pending',verified_by=NULL,version=version+1,note=note||'；发生耗材退回，待重新核验' WHERE id=?",(line_amount(net,lot['unit_cents']),cost['id']))
    return {'id':mid}

@command('cost.record','finance','clinic_id,doctor_id,quarter,kind,mode,reference,amount_cents,note,source_type,source_id')
def cost_record(c,u,d,cfg):
    cid=d.i('clinic_id');clinic_scope(u,cid);did=d.d.get('doctor_id') or None;q=d.date('quarter');quarter_end(q);kind=d.choice('kind',['supply','lab','operating']);mode=d.choice('mode',['detail','summary']);source=d.choice('source_type',['manual','material','lab'],'manual');sourceid=d.d.get('source_id') or None
    if did:one(c,'SELECT id FROM doctor WHERE id=?',(did,))
    if kind!='operating' and not did:raise Error('用品/加工成本须先明确负责医生。')
    amount=d.i('amount_cents',minimum=0);note=d.s('note')
    if source=='lab':
        lab=one(c,"SELECT * FROM lab_order WHERE id=? AND status IN('ready','used','cancelled')",(sourceid,))
        if lab['clinic_id']!=cid or lab['doctor_id']!=did or kind!='lab' or amount!=lab['quoted_cents']:raise Error('加工成本须与已核实加工单一致。')
    if source=='material':
        x=one(c,'SELECT m.*,l.unit_cents,l.clinic_id FROM material_use m JOIN material_lot l ON l.id=m.lot_id WHERE m.id=?',(sourceid,))
        if x['clinic_id']!=cid or x['doctor_id']!=did or x['quantity_milli']<=0 or kind!='supply':raise Error('耗材成本来源不匹配。')
        # Actual net consumed quantity for the original usage includes any returned quantity.
        back=c.execute("SELECT COALESCE(SUM(quantity_milli),0) FROM material_use WHERE reason LIKE ? AND lot_id=? AND visit_id=?",(f'退回#{x["id"]}:%',x['lot_id'],x['visit_id'])).fetchone()[0]
        if amount!=line_amount(x['quantity_milli']+back,x['unit_cents']):raise Error('耗材成本不等于核实后的净使用量×成本价。')
    if sourceid and c.execute("SELECT 1 FROM cost WHERE source_type=? AND source_id=? AND status<>'void'",(source,sourceid)).fetchone():raise Error('该成本来源已经登记。',409)
    if kind in ['supply','lab'] and c.execute("SELECT 1 FROM cost WHERE clinic_id=? AND doctor_id=? AND quarter=? AND kind IN('supply','lab') AND status<>'void' AND (mode='summary' OR ?='summary')",(cid,did,q,mode)).fetchone():raise Error('用品/加工汇总和明细不能同时覆盖同一医生期间，请先核对采用层级。',409)
    return {'id':add(c,'cost',clinic_id=cid,doctor_id=did,quarter=q,kind=kind,mode=mode,reference=d.s('reference'),amount_cents=amount,note=note,source_type=source,source_id=sourceid,actor_id=u['id'],at=cfg.stamp())}

@command('cost.verify','finance,operations','id,version,accept,note')
def cost_verify(c,u,d,cfg):
    k=one(c,'SELECT * FROM cost WHERE id=?',(d.i('id'),));clinic_scope(u,k['clinic_id']);version(k,d.i('version'))
    if k['status']!='pending':raise Error('此成本来源已处理。',409)
    if d.b('accept') and not cost_source_valid(c,k):raise Error('成本来源已变化，请核对最新实际领用/加工责任。',409)
    c.execute('UPDATE cost SET status=?,verified_by=?,note=note||?,version=version+1 WHERE id=?',('verified' if d.b('accept') else 'void',u['id'],'；核验：'+d.s('note'),k['id']));return {'id':k['id']}

@command('cost.allocate','finance','id,version')
def cost_allocate(c,u,d,cfg):
    k=one(c,'SELECT * FROM cost WHERE id=?',(d.i('id'),));clinic_scope(u,k['clinic_id']);version(k,d.i('version'))
    if k['status']!='verified' or k['doctor_id'] or k['kind']!='operating':raise Error('仅核验后的公共运营费用需要分摊。')
    end=quarter_end(k['quarter']);hours=rows(c,"SELECT s.doctor_id,SUM(w.minutes) AS minutes FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.clinic_id=? AND w.status='confirmed' AND w.starts>=? AND w.starts<? GROUP BY s.doctor_id",(k['clinic_id'],k['quarter'],end));weights={h['doctor_id']:h['minutes'] for h in hours}
    if c.execute("SELECT 1 FROM workhour w JOIN schedule s ON s.id=w.schedule_id WHERE s.clinic_id=? AND w.starts>=? AND w.starts<? AND w.status='pending'",(k['clinic_id'],k['quarter'],end)).fetchone():raise Error('仍有实际工时待核实。',409)
    shares=distribute(k['amount_cents'],weights);ver=k['version']+1
    for did,value in shares.items():add(c,'cost_share',cost_id=k['id'],doctor_id=did,amount_cents=value,basis_minutes=weights[did],version=ver)
    c.execute('UPDATE cost SET version=? WHERE id=?',(ver,k['id']));return {'id':k['id'],'shares':shares}

@command('coverage.confirm','finance','quarter,clinic_id,doctor_id,income_checked,supply_checked,operating_checked,notes')
def coverage_confirm(c,u,d,cfg):
    q=d.date('quarter');quarter_end(q);cid=d.i('clinic_id');clinic_scope(u,cid);did=d.i('doctor_id');one(c,'SELECT id FROM doctor WHERE id=?',(did,))
    values=[int(d.b(x)) for x in ['income_checked','supply_checked','operating_checked']]
    c.execute('INSERT INTO coverage(quarter,clinic_id,doctor_id,income_checked,supply_checked,operating_checked,notes,actor_id) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(quarter,clinic_id,doctor_id) DO UPDATE SET income_checked=excluded.income_checked,supply_checked=excluded.supply_checked,operating_checked=excluded.operating_checked,notes=excluded.notes,actor_id=excluded.actor_id,version=coverage.version+1',[q,cid,did,*values,d.s('notes'),u['id']]);return {'id':did}

@command('coverage.zero','finance','quarter,clinic_id,reason')
def zero_clinic(c,u,d,cfg):
    q=d.date('quarter');end=quarter_end(q);cid=d.i('clinic_id');clinic_scope(u,cid)
    if c.execute('SELECT 1 FROM visit WHERE clinic_id=? AND arrived_at>=? AND arrived_at<?',(cid,q,end)).fetchone() or c.execute('SELECT 1 FROM cost WHERE clinic_id=? AND quarter=?',(cid,q)).fetchone():raise Error('该门店有业务发生，不能声明全期无业务。')
    c.execute('INSERT INTO quarter_zero_clinic VALUES(?,?,?,?) ON CONFLICT(quarter,clinic_id) DO UPDATE SET reason=excluded.reason,actor_id=excluded.actor_id',(q,cid,d.s('reason'),u['id']));return {'id':cid}

@command('daily.close','finance,manager','clinic_id,day,reason')
def daily_close(c,u,d,cfg):
    cid=d.i('clinic_id');day=d.date('day');report=daily_report(c,cfg,u,cid,day)
    if day>cfg.today():raise Error('不能对未来营业日做日结。')
    if report['pending_payments'] or report['unfinished_visits']:raise Error('日报仍有资金待核或就诊未办结，请先处理。',409)
    return {'id':add(c,'daily_close',clinic_id=cid,day=day,report=js(report),digest=report['digest'],actor_id=u['id'],at=cfg.stamp()),'reason':d.s('reason')}

@command('quarter.submit','finance','quarter,reason')
def quarter_submit(c,u,d,cfg):
    q=d.date('quarter');end=quarter_end(q)
    allclinics={x[0] for x in c.execute("SELECT id FROM clinic WHERE active=1 UNION SELECT clinic_id FROM cost WHERE quarter=? AND status<>'void' UNION SELECT clinic_id FROM visit WHERE ended_at>=? AND ended_at<? UNION SELECT clinic_id FROM schedule WHERE starts>=? AND starts<?",(q,q,end,q,end))}
    if not allclinics<=set(u['clinic_ids']):raise Error('全链季度核算要求所有有效门店权限。',403)
    report=quarter_report(c,cfg,u,q)
    if report['missing']:raise Error('来源尚不完整：'+'；'.join(report['missing'][:5]),409)
    n=c.execute('SELECT COALESCE(MAX(number),0)+1 FROM period_snapshot WHERE quarter=?',(q,)).fetchone()[0]
    return {'id':add(c,'period_snapshot',quarter=q,number=n,report=js(report),digest=report['digest'],reason=d.s('reason'),actor_id=u['id'],at=cfg.stamp())}

@command('quarter.approve','operations','id,accept,reason')
def quarter_approve(c,u,d,cfg):
    s=one(c,'SELECT * FROM period_snapshot WHERE id=?',(d.i('id'),))
    if s['status']!='pending' or s['actor_id']==u['id']:raise Error('需由另一授权人员审批待核季度。',403)
    report=json.loads(s['report'])
    if not set(report['clinic_ids'])<=set(u['clinic_ids']):raise Error('当前授权不足以审核该季度。',403)
    if d.b('accept'):
        current=quarter_report(c,cfg,{**u,'clinic_ids':report['clinic_ids']},s['quarter'])
        if current['missing'] or current['digest']!=s['digest']:raise Error('来源已变化，请财务重新提交最新季度版本。',409)
        c.execute("UPDATE period_snapshot SET status='superseded' WHERE quarter=? AND status='approved'",(s['quarter'],))
    c.execute('UPDATE period_snapshot SET status=?,approved_by=?,approved_at=? WHERE id=?',('approved' if d.b('accept') else 'rejected',u['id'],cfg.stamp(),s['id']));return {'id':s['id'],'reason':d.s('reason')}

@command('distribution.record','operations','snapshot_id,decision,reference')
def distribution_record(c,u,d,cfg):
    s=one(c,"SELECT * FROM period_snapshot WHERE id=? AND status='approved'",(d.i('snapshot_id'),));r=json.loads(s['report'])
    if not set(r['clinic_ids'])<=set(u['clinic_ids']):raise Error('没有该季度范围权限。',403)
    return {'id':add(c,'distribution',snapshot_id=s['id'],decision=d.s('decision'),reference=d.s('reference'),actor_id=u['id'],at=cfg.stamp())}

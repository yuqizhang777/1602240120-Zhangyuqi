from .core import *
from .queries import DATA_ROLES,list_data,detail
from .finance import scope_sql

SECTIONS=[('appointments','预约安排'),('visits','就诊记录'),('plans','治疗方案'),('invoices','费用结算'),('payments','资金记录'),('refunds','退款办理'),('tasks','复诊随访'),('labs','加工协作'),('complaints','服务事项')]

def own_charges(c,u,pid,page,size):
    need(u,'doctor');cw,ca=scope_sql(u,'v.clinic_id')
    base=' FROM visit v JOIN invoice i ON i.visit_id=v.id JOIN invoice_version iv ON iv.invoice_id=i.id AND iv.number=i.current_version JOIN clinic k ON k.id=v.clinic_id WHERE v.patient_id=? AND v.doctor_id=? AND '+cw
    args=[pid,u['doctor_id'],*ca];total=c.execute('SELECT COUNT(*)'+base,args).fetchone()[0];page=min(max(page,1),max(1,(total+size-1)//size))
    items=rows(c,'SELECT v.id,v.ended_at AS at,i.number AS invoice_number,k.name AS clinic_name,iv.total_cents,i.current_version,CASE WHEN iv.clinical_revision<>v.revision THEN \'待更新结算\' ELSE \'已出具\' END AS billing_state'+base+' ORDER BY v.ended_at DESC,v.id DESC LIMIT ? OFFSET ?',[*args,size,(page-1)*size])
    return {'items':items,'total':total,'page':page,'size':size}

def workspace(c,u,cfg,pid,section='overview',page=1):
    patient=patient_access(c,u,pid,cfg);pid=patient['id']
    available=[(k,label) for k,label in SECTIONS if has_role(u,*DATA_ROLES[k])]
    if u['role']=='doctor':available.insert(3,('charges','本人诊疗费用'))
    if section not in ['overview',*[k for k,_ in available]]:raise Error('当前岗位无权调阅这个患者栏目。',403)
    tabs=[];recent=[];data=None
    for kind,title in available:
        result=own_charges(c,u,pid,page if section==kind else 1,10 if section==kind else 2) if kind=='charges' else list_data(c,u,cfg,kind,patient_id=pid,page=page if section==kind else 1,size=10 if section==kind else 2)
        tabs.append({'key':kind,'label':title,'count':result['total']})
        if section==kind:data=result
        if section=='overview' and kind in ['appointments','visits','plans','invoices','tasks']:
            for x in result['items']:
                recent.append({'id':x['id'],'kind':kind,'title':x.get('title') or x.get('number') or title,'caption':x.get('doctor_name') or x.get('owner_name') or title,'status':x.get('status'),'at':x.get('starts') or x.get('arrived_at') or x.get('first_issued_at') or x.get('created_at') or x.get('due_date'),'label':title})
    # Keep administrative and clinical readers on their existing scope; no raw notes here.
    patient={k:patient[k] for k in ['id','number','name','birth_date','phone','address','email','emergency_name','emergency_phone','allergy_status','version']}
    patient['allergies']=rows(c,'SELECT name FROM allergy WHERE patient_id=? AND active=1',(pid,))
    return {'patient':patient,'sections':tabs,'section':section,'data':data,'recent':sorted(recent,key=lambda x:x['at'] or '',reverse=True)[:8]}

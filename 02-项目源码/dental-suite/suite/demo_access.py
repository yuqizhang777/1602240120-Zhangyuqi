"""Only predeclared local demo identities may be advertised on the login page."""
from functools import lru_cache
from .core import DEFAULT_PASSWORD,password_matches,one

DEMO_ACCOUNTS=[
    ('admin','primary','管理员','统一管理门诊资源、运营审批、账号与数据维护'),
    ('doctor_lin','primary','医生 · 林知衡','接诊、病历、治疗方案、加工验收与诊疗协作'),
    ('frontdesk','primary','接待人员','患者建档、预约、收费登记、随访与加工联系'),
    ('finance','primary','财务人员','到账核验、退款、成本与季度核算'),
    ('patient_lin','primary','患者 · 林晓','查看本人预约、治疗计划、费用与随访'),
    ('doctor_xu','review','临床复核 · 许静澜','另一位医生，用于独立复核临床更正'),
    ('operations','review','专项运营复核','需要不同管理人员复核的账号授权与业务审批'),
    ('manager','review','专项门店管理','湖畔门店范围内的管理与复核演示'),
    ('front_south','scope','城南接待','另一门店的接待人员，用于验证门店范围'),
    ('doctor_zhou','scope','跨店医生 · 周明远','北苑门诊，用于体验跨店转诊接收'),
    ('patient_chen','scope','患者 · 陈静','另一位患者，用于验证患者资料隔离'),
    ('nurse','collaboration','诊疗助理','可选协作身份：加工收件、耗材与诊疗协作'),
    ('followup','collaboration','随访协作','可选协作身份：专人负责复诊与随访联系'),
    ('lab','collaboration','加工机构','可选外部入口：查看本机构委托并反馈进度'),
]
GROUPS=[{'id':'primary','label':'主要工作台'},{'id':'review','label':'独立复核'},{'id':'scope','label':'跨店与资料隔离'},{'id':'collaboration','label':'可选协作岗位'}]

@lru_cache(maxsize=64)
def uses_default(encoded):return password_matches(DEFAULT_PASSWORD,encoded)

PUBLIC_STAFF = (
    ('demo_manager','clinic_admin','管理员','查看门诊经营、资源和审批总览（只读）',None),
    ('demo_doctor','doctor','医生','接诊、病历与治疗方案',None),
    ('demo_front','front','接待','建档、预约与到诊登记',None),
    ('demo_finance','finance','财务','结算、到账核验与费用明细',None),
)

def role_password(username):
    import hmac, os
    key=os.getenv('YUNQI_PUBLIC_ROLE_KEY','')
    return hmac.digest(key.encode(), username.encode(), 'sha256').hex()[:24] if len(key)>=32 else None

def provision_public(c,cfg):
    from .core import password_hash, js
    if not (cfg.demo and cfg.secure and role_password('demo_manager')):
        return
    if not c.execute("SELECT 1 FROM meta WHERE key='demo' AND value='1'").fetchone():
        return
    for name,role,title,_,doctor in PUBLIC_STAFF:
        if not c.execute('SELECT 1 FROM account WHERE username=?',(name,)).fetchone():
            if role=='doctor':
                from datetime import timedelta
                doctor=c.execute("INSERT INTO doctor(code,name,title,expertise) VALUES ('DEMO-WEB','课程演示医生','综合口腔','综合口腔')").lastrowid
                c.execute("INSERT INTO qualification(doctor_id,category,proof,valid_from,status,reason) VALUES (?,'口腔医学','课程合成记录',?,'approved','课程演示')",(doctor,cfg.today()))
                for offset in range(1,15):
                    day=(cfg.now().date()+timedelta(days=offset)).isoformat()
                    c.execute("INSERT INTO schedule(doctor_id,clinic_id,starts,ends) VALUES (?,1,?,?)",(doctor,day+' 09:00:00',day+' 12:00:00'))
            c.execute('INSERT INTO account(username,display_name,password_hash,roles,clinic_ids,doctor_id,maintenance_access) VALUES (?,?,?,?,?,?,0)',
                      (name,title+'（课程演示）',password_hash(role_password(name)),js([role]),js([1]),doctor))

def catalog(c,cfg,web=False):
    flag=one(c,"SELECT value FROM meta WHERE key='demo'",required=False)
    if cfg.demo and cfg.secure and flag and flag['value']=='1':
        import os, json
        password=os.getenv('YUNQI_PUBLIC_PATIENT_PASSWORD')
        account=one(c,"SELECT roles,enabled,must_change,password_hash,patient_id FROM account WHERE username='patient_lin'",required=False)
        if password and account and account['enabled'] and not account['must_change'] and account['patient_id']==1 and json.loads(account['roles'])==['patient'] and password_matches(password, account['password_hash']):
            patient={'username':'patient_lin','password':password}
            if web and role_password('demo_manager'):
                entries=[]
                for name,role,title,description,doctor in PUBLIC_STAFF:
                    row=one(c,'SELECT * FROM account WHERE username=?',(name,),False)
                    if role=='doctor':
                        profile=one(c,"SELECT id FROM doctor WHERE code='DEMO-WEB'",required=False)
                        if not profile:continue
                        doctor=profile['id']
                    secret=role_password(name)
                    if (row and row['enabled'] and not row['must_change'] and not row['maintenance_access']
                        and json.loads(row['roles'])==[role] and json.loads(row['clinic_ids'])==[1]
                        and row['doctor_id']==doctor and not row['patient_id'] and not row['lab_id']
                        and password_matches(secret,row['password_hash'])):
                        entries.append(dict(username=name,password=secret,title=title,description=description,primary=True))
                entries.append(dict(**patient,title='患者',description='我的预约、治疗进度与随访',primary=True))
                return dict(enabled=True,publicRoles=True,accounts=entries,groups=[])
            return {'enabled':False,'accounts':[],'groups':[],'publicPatient':patient}
    if not cfg.demo or cfg.secure or not flag or flag['value']!='1':return {'enabled':False,'accounts':[],'groups':[]}
    result=[]
    for username,group,title,description in DEMO_ACCOUNTS:
        a=one(c,'SELECT enabled,password_hash FROM account WHERE username=?',(username,),False)
        if not a:continue
        state='disabled' if not a['enabled'] else 'default' if uses_default(a['password_hash']) else 'changed'
        result.append({'username':username,'group':group,'primary':group=='primary','title':title,'description':description,'password':DEFAULT_PASSWORD if state=='default' else None,'state':state})
    return {'enabled':True,'accounts':result,'groups':GROUPS}

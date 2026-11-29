from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime,date,timedelta,timezone
from pathlib import Path
import base64,hashlib,hmac,json,os,re,secrets,sqlite3,time

ROOT=Path(__file__).resolve().parents[1]
ZONE=timezone(timedelta(hours=8));DEFAULT_PASSWORD='DentalSuite2026!'
ROLES={'clinic_admin':'管理员','doctor':'医生','front':'接待人员','finance':'财务人员','patient':'患者','admin':'专项系统管理','nurse':'诊疗助理','manager':'专项门店管理','operations':'专项运营复核','care':'协作随访','lab':'加工机构'}
PRIMARY_ROLES={k:ROLES[k] for k in ['clinic_admin','doctor','front','finance','patient']}
ROLE_GRANTS={'clinic_admin':{'clinic_admin','admin','operations','manager'}}

@dataclass
class Config:
    database:Path=ROOT/'data/suite.sqlite'
    demo:bool=True
    secure:bool=False
    password:str=DEFAULT_PASSWORD
    fixed_now:datetime|None=None
    @classmethod
    def env(cls):return cls(Path(os.getenv('SUITE_DATABASE',str(ROOT/'data/suite.sqlite'))),os.getenv('SUITE_DEMO','1')=='1',os.getenv('SUITE_SECURE','0')=='1',os.getenv('SUITE_PASSWORD',DEFAULT_PASSWORD))
    def now(self):return self.fixed_now or datetime.now(ZONE).replace(tzinfo=None)
    def stamp(self):return self.now().strftime('%Y-%m-%d %H:%M:%S')
    def today(self):return self.now().date().isoformat()
    @property
    def files(self):return self.database.parent/'attachments'

class Error(Exception):
    def __init__(self,message,status=400):self.message=message;self.status=status

def js(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def digest(x):return hashlib.sha256(x.encode() if isinstance(x,str) else x).hexdigest()
def password_hash(value):
    salt=secrets.token_bytes(16);key=hashlib.scrypt(value.encode(),salt=salt,n=16384,r=8,p=1,dklen=32)
    return base64.b64encode(salt).decode()+'$'+base64.b64encode(key).decode()
def password_matches(value,encoded):
    try:
        salt,key=encoded.split('$');return hmac.compare_digest(hashlib.scrypt(value.encode(),salt=base64.b64decode(salt),n=16384,r=8,p=1,dklen=32),base64.b64decode(key))
    except (ValueError,TypeError):return False
def validate_password(config,value):
    if not isinstance(value,str) or not 12<=len(value)<=150:raise Error('密码须为12至150位。')
    if not all(re.search(p,value) for p in [r'[A-Z]',r'[a-z]',r'[0-9]']):raise Error('密码须包含大写字母、小写字母和数字。')
    if config.secure and value==DEFAULT_PASSWORD:raise Error('公网环境不能使用本地演示密码。')
def rows(c,sql,args=()):return [dict(r) for r in c.execute(sql,args)]
def one(c,sql,args=(),required=True):
    r=c.execute(sql,args).fetchone()
    if r is None and required:raise Error('记录不存在，或当前账号无权访问。',404)
    return dict(r) if r else None
def add(c,table,**values):return c.execute('INSERT INTO '+table+' ('+','.join(values)+') VALUES ('+','.join('?' for _ in values)+')',list(values.values())).lastrowid
def audit(c,u,action,entity,entity_id,detail,now):add(c,'audit',actor_id=u['id'] if u else None,role=u['role'] if u else None,action=action,entity_type=entity,entity_id=str(entity_id),detail=js(detail),at=now)
def has_role(u,*roles):return bool(ROLE_GRANTS.get(u['role'],{u['role']})&set(roles))
def need(u,*roles):
    if not has_role(u,*roles):raise Error('当前岗位无权办理此项业务。',403)
def is_admin_role(roles):return bool(set(roles)&{'admin','clinic_admin'})
def other_admin_count(c,aid):return c.execute("SELECT COUNT(*) FROM account WHERE enabled=1 AND id<>? AND (roles LIKE '%\"admin\"%' OR roles LIKE '%\"clinic_admin\"%')",(aid,)).fetchone()[0]
def clinic_scope(u,cid):
    if cid not in u['clinic_ids']:raise Error('门诊不在当前授权范围。',403)
def maintenance_allowed(c,u):
    a=one(c,'SELECT maintenance_access FROM account WHERE id=?',(u['id'],),False)
    clinics={r[0] for r in c.execute('SELECT id FROM clinic')}
    return bool(has_role(u,'admin') and a and a['maintenance_access'] and clinics<=set(u['clinic_ids']))
def need_maintenance(c,u):
    if not maintenance_allowed(c,u):raise Error('此操作须由具有全门店范围和独立运维授权的管理员办理。',403)
def account_in_scope(c,u,a):
    scope=set(json.loads(a['clinic_ids']) if isinstance(a['clinic_ids'],str) else a['clinic_ids'])
    if a.get('patient_id'):scope.update(r[0] for r in c.execute('SELECT clinic_id FROM patient_clinic WHERE patient_id=?',(a['patient_id'],)))
    if a.get('lab_id') or 'admin' in (json.loads(a['roles']) if isinstance(a['roles'],str) else a['roles']):scope.update(r[0] for r in c.execute('SELECT id FROM clinic'))
    return scope<=set(u['clinic_ids'])
def need_account_scope(c,u,a):
    if not account_in_scope(c,u,a):raise Error('目标账号包含未获授权的门店，不能操作。',403)
def need_account_assignment(c,u,roles,clinics):
    if not set(clinics)<=set(u['clinic_ids']):raise Error('不能授予超出本人范围的门店。',403)
    if 'admin' in roles:need_maintenance(c,u)
def version(obj,value):
    if type(value)!=int or obj['version']!=value:raise Error('记录已变化，请刷新后核对再提交。',409)
def canonical(c,pid):
    p=one(c,'SELECT * FROM patient WHERE id=?',(pid,));seen=set()
    while p['merged_into']:
        if p['id'] in seen:raise Error('患者映射异常，请联系管理员。',409)
        seen.add(p['id']);p=one(c,'SELECT * FROM patient WHERE id=?',(p['merged_into'],))
    return p

def patient_access(c,u,pid,cfg,clinical=False):
    p=canonical(c,pid);pid=p['id']
    if u['role']=='patient':
        if u['patient_id']!=pid and not c.execute('SELECT 1 FROM guardian WHERE account_id=? AND patient_id=? AND active=1 AND expires_on>=?',(u['id'],pid,cfg.today())).fetchone():raise Error('无权访问该患者。',404)
    elif u['role']=='doctor':
        relation=c.execute("SELECT 1 FROM visit WHERE patient_id=? AND doctor_id=? UNION SELECT 1 FROM plan WHERE patient_id=? AND doctor_id=? AND status IN('draft','awaiting','active','paused') UNION SELECT 1 FROM appointment WHERE patient_id=? AND doctor_id=? AND status IN('confirmed','arrived') UNION SELECT 1 FROM stage WHERE doctor_id=? AND plan_id IN(SELECT id FROM plan WHERE patient_id=?)",(pid,u['doctor_id'],pid,u['doctor_id'],pid,u['doctor_id'],u['doctor_id'],pid)).fetchone()
        grant=c.execute('SELECT 1 FROM access_grant WHERE account_id=? AND patient_id=? AND active=1 AND expires_on>=?',(u['id'],pid,cfg.today())).fetchone()
        if not relation and not grant:raise Error('该患者不在本人接诊或授权范围。',404)
    else:
        need(u,'front','nurse','care','manager','operations','finance')
        if clinical:raise Error('当前岗位不能调阅临床内容。',403)
        if not set(r[0] for r in c.execute('SELECT clinic_id FROM patient_clinic WHERE patient_id=?',(pid,)))&set(u['clinic_ids']):raise Error('无权访问该患者。',404)
    return p

def visit_access(c,u,vid,cfg,write=False):
    v=one(c,'SELECT * FROM visit WHERE id=?',(vid,))
    patient_access(c,u,v['patient_id'],cfg)
    if u['role']!='patient':clinic_scope(u,v['clinic_id'])
    if write:
        need(u,'doctor')
        if v['doctor_id']!=u['doctor_id']:raise Error('只能维护本人负责的就诊。',403)
    return v

def plan_access(c,u,pid,cfg,write=False):
    p=one(c,'SELECT * FROM plan WHERE id=?',(pid,));patient_access(c,u,p['patient_id'],cfg)
    if u['role']!='patient' and p['clinic_id'] not in u['clinic_ids']:
        if write or u['role']!='doctor' or not c.execute('SELECT 1 FROM stage s JOIN plan_version v ON v.id=s.version_id WHERE s.plan_id=? AND v.number=? AND s.doctor_id=? AND s.clinic_id IN('+','.join('?'*len(u['clinic_ids']))+')',(pid,p['current_version'],u['doctor_id'],*u['clinic_ids'])).fetchone():raise Error('方案不在当前授权范围。',403)
    if write:
        need(u,'doctor')
        if p['doctor_id']!=u['doctor_id']:raise Error('只能维护本人负责的方案。',403)
    return p

def invoice_access(c,u,iid,cfg):
    i=one(c,'SELECT i.*,v.patient_id,v.doctor_id,v.clinic_id,v.ended_at FROM invoice i JOIN visit v ON v.id=i.visit_id WHERE i.id=?',(iid,));patient_access(c,u,i['patient_id'],cfg)
    if u['role']!='patient':clinic_scope(u,i['clinic_id'])
    return i

def auth(c,request,write=False,allow_change=False):
    token=request.cookies.get('suite_session','');s=one(c,'SELECT * FROM session WHERE token_hash=? AND expires>?',(digest(token),int(time.time())),False)
    if not s:raise Error('登录已失效，请重新登录。',401)
    u=one(c,'SELECT id,username,display_name,roles,clinic_ids,doctor_id,patient_id,lab_id,enabled,must_change,version FROM account WHERE id=?',(s['account_id'],))
    u['roles']=json.loads(u['roles']);u['clinic_ids']=json.loads(u['clinic_ids']);u['role']=s['role'];u['csrf']=s['csrf'];u['role_name']=ROLES.get(s['role'],s['role'])
    if not u['enabled'] or s['role'] not in u['roles']:raise Error('账号或当前岗位已停用。',401)
    if write and not hmac.compare_digest(request.headers.get('X-CSRF-Token',''),s['csrf']):raise Error('页面校验失效，请刷新后重试。',403)
    if u['username'] in {'demo_manager','demo_doctor','demo_front','demo_finance'}:
        if request.url.path=='/api/password':
            raise Error('公开演示账号由课程管理员维护。',403)
        if u['username']=='demo_manager' and request.method!='GET' and request.url.path!='/api/logout':
            raise Error('管理演示仅供查看。',403)
    if u['must_change'] and not allow_change:raise Error('请先更换初始密码。',403)
    return u

class DB:
    def __init__(self,config):self.config=config
    @contextmanager
    def connect(self,write=False):
        c=sqlite3.connect(self.config.database,timeout=15,isolation_level=None);c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=15000');c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            yield c
            if write:c.commit()
        finally:
            if c.in_transaction:c.rollback()
            c.close()
    def initialize(self):
        cfg=self.config
        validate_password(cfg,cfg.password)
        if cfg.secure and len(cfg.password)<16:raise RuntimeError('公网初始化密码至少16位，请设置 SUITE_PASSWORD。')
        if not cfg.demo and cfg.password==DEFAULT_PASSWORD:raise RuntimeError('非演示环境须设置独立 SUITE_PASSWORD。')
        cfg.database.parent.mkdir(parents=True,exist_ok=True);cfg.files.mkdir(exist_ok=True)
        c=sqlite3.connect(cfg.database)
        try:
            c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA foreign_keys=ON')
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name='account'").fetchone():c.executescript((ROOT/'suite/schema.sql').read_text(encoding='utf-8'));c.commit()
        finally:c.close()
        with self.connect(True) as c:
            from .migrations import upgrade_workspaces,upgrade_patient_portal
            upgrade_patient_portal(c,cfg)
            if not c.execute('SELECT 1 FROM account').fetchone():
                from .seed import seed
                seed(c,cfg)
            upgrade_workspaces(c,cfg)
            from .demo_access import provision_public
            provision_public(c,cfg)
            if cfg.secure and any(password_matches(DEFAULT_PASSWORD,r[0]) for r in c.execute('SELECT password_hash FROM account WHERE enabled=1')):raise RuntimeError('存在默认演示密码，请先更换或使用独立数据库。')

class Data:
    def __init__(self,data):
        if not isinstance(data,dict):raise Error('业务条目必须为对象。')
        self.d=data
    def s(self,key,default=None,minimum=1,maximum=2000):
        v=self.d.get(key,default)
        if not isinstance(v,str) or not minimum<=len(v.strip())<=maximum:raise Error(f'{key} 必须是{minimum}至{maximum}字的文本。')
        return v.strip()
    def i(self,key,default=None,minimum=1,maximum=1000000000):
        v=self.d.get(key,default)
        if type(v)!=int or not minimum<=v<=maximum:raise Error(f'{key} 数值不合法。')
        return v
    def b(self,key,default=False):
        v=self.d.get(key,default)
        if type(v)!=bool:raise Error(f'{key} 必须为是或否。')
        return v
    def arr(self,key,minimum=0,maximum=200):
        v=self.d.get(key,[])
        if not isinstance(v,list) or not minimum<=len(v)<=maximum:raise Error(f'{key} 条目数量不合法。')
        return v
    def date(self,key,default=None):
        v=self.s(key,default,maximum=10)
        try:return date.fromisoformat(v).isoformat()
        except ValueError:raise Error(f'{key} 日期不合法。')
    def ts(self,key,default=None):
        v=self.s(key,default,maximum=30)
        try:t=datetime.fromisoformat(v)
        except ValueError:raise Error(f'{key} 时间不合法。')
        if t.tzinfo:raise Error('请填写不带时区的北京时间。')
        return t.strftime('%Y-%m-%d %H:%M:%S')
    def choice(self,key,choices,default=None):
        v=self.s(key,default)
        if v not in choices:raise Error(f'{key} 选项不合法。')
        return v

def setting(c,key,default,cfg):
    r=one(c,'SELECT value FROM setting WHERE key=? AND effective_from<=? ORDER BY version DESC LIMIT 1',(key,cfg.today()),False)
    return json.loads(r['value']) if r else default

def quarter(day):
    d=date.fromisoformat(day[:10]);return f'{d.year}-{((d.month-1)//3)*3+1:02}-01'
def quarter_end(q):
    d=date.fromisoformat(q)
    if d.day!=1 or d.month not in [1,4,7,10]:raise Error('季度必须为1、4、7或10月的第一天。')
    return date(d.year+1,1,1).isoformat() if d.month==10 else date(d.year,d.month+3,1).isoformat()
def line_amount(quantity,price):return (quantity*price+500)//1000

def price_for(c,service_id,clinic_id,day):
    return one(c,'SELECT * FROM price WHERE service_id=? AND (clinic_id=? OR clinic_id IS NULL) AND effective_from<=? AND (effective_until IS NULL OR effective_until>?) ORDER BY clinic_id IS NULL,id DESC LIMIT 1',(service_id,clinic_id,day[:10],day[:10]))
def treatment_line(c,item,clinic_id,day):
    if not isinstance(item,dict) or set(item)-{'service_id','quantity_milli','tooth'}:raise Error('治疗行包含非法字段。')
    d=Data(item);s=one(c,'SELECT * FROM service WHERE id=? AND active=1',(d.i('service_id'),));q=d.i('quantity_milli',minimum=1,maximum=100000)
    if q%s['quantity_step']:raise Error(f'{s["name"]} 数量不符合单位步长。')
    tooth=d.s('tooth','全口',maximum=20)
    if not re.fullmatch(r'全口|[1-4][1-8]|[5-8][1-5]',tooth) or (s['needs_tooth'] and tooth=='全口'):raise Error('请填写项目适用的FDI牙位。')
    p=price_for(c,s['id'],clinic_id,day)
    return {'service_id':s['id'],'quantity_milli':q,'tooth':tooth,'unit_cents':p['cents'],'label':s['name'],'unit':s['unit'],'total_cents':line_amount(q,p['cents'])}

def clinician_ok(c,did,service_id,day):
    one(c,'SELECT id FROM doctor WHERE id=? AND active=1',(did,));s=one(c,'SELECT * FROM service WHERE id=? AND active=1',(service_id,))
    if s['qualification'] and not c.execute("SELECT 1 FROM qualification WHERE doctor_id=? AND category=? AND status='approved' AND valid_from<=? AND (valid_until IS NULL OR valid_until>=?)",(did,s['qualification'],day[:10],day[:10])).fetchone():raise Error('医生尚无该项目要求的有效已核验资质。',409)
    return s

def task(c,cfg,kind,title,source_type,source_id,patient_id=None,clinic_id=None,doctor_id=None,stage_id=None,visit_id=None,owner_id=None,due_date=None):
    old=one(c,'SELECT * FROM task WHERE kind=? AND source_type=? AND source_id=?',(kind,source_type,source_id),False)
    if old:
        if old['status'] in ['closed','terminated'] and kind in ['coordination','lab_delay','billing']:
            c.execute("UPDATE task SET status='open',closed_at=NULL,result='',title=?,due_date=?,version=version+1 WHERE id=?",(title,due_date or cfg.today(),old['id']))
        return old['id']
    preferred={'booking':'front','billing':'front','balance_review':'finance','arrears':'front','coordination':'front','lab_delay':'front','followup':'front','recall':'front'}.get(kind)
    if owner_id is None and preferred:
        a=next((a for a in rows(c,'SELECT id,roles,clinic_ids FROM account WHERE enabled=1 ORDER BY id') if preferred in json.loads(a['roles']) and clinic_id in json.loads(a['clinic_ids'])),None)
        if a:owner_id=a['id']
    if owner_id is None and doctor_id:
        r=one(c,'SELECT id FROM account WHERE doctor_id=? AND enabled=1',(doctor_id,),False);owner_id=r['id'] if r else None
    return add(c,'task',kind=kind,title=title,source_type=source_type,source_id=source_id,patient_id=patient_id,clinic_id=clinic_id,doctor_id=doctor_id,stage_id=stage_id,visit_id=visit_id,owner_id=owner_id,due_date=due_date or cfg.today(),created_at=cfg.stamp())
def close_tasks(c,cfg,source_type,source_id,kind=None,result='关联业务已完成'):
    sql="UPDATE task SET status='closed',result=?,closed_at=?,version=version+1 WHERE source_type=? AND source_id=? AND status NOT IN('closed','terminated')";args=[result,cfg.stamp(),source_type,source_id]
    if kind:sql+=' AND kind=?';args.append(kind)
    c.execute(sql,args)

def stage_ready(c,sid,pid,did,cid):
    s=one(c,'SELECT s.*,p.patient_id,p.status AS plan_status,p.current_version,pv.number AS plan_number,pv.status AS version_status FROM stage s JOIN plan p ON p.id=s.plan_id JOIN plan_version pv ON pv.id=s.version_id WHERE s.id=?',(sid,))
    if s['patient_id']!=pid or s['doctor_id']!=did or s['clinic_id']!=cid:raise Error('阶段、患者、医生和门店不匹配。')
    if s['status']!='planned' or s['plan_status']!='active' or s['version_status']!='accepted' or s['plan_number']!=s['current_version']:raise Error('该疗程阶段目前不可安排。',409)
    if c.execute("SELECT 1 FROM stage WHERE version_id=? AND position<? AND status NOT IN('done','cancelled')",(s['version_id'],s['position'])).fetchone():raise Error('请先完成前置治疗阶段。',409)
    if s['needs_lab'] and not c.execute("SELECT 1 FROM lab_order WHERE stage_id=? AND status IN('ready','used')",(sid,)).fetchone():raise Error('本阶段加工件尚未通过医生验收。',409)
    return s

def check_slot(c,cfg,did,pid,cid,rid,sid,starts,ends,exclude=0):
    clinician_ok(c,did,sid,starts);clinic=one(c,'SELECT * FROM clinic WHERE id=? AND active=1',(cid,));room=one(c,'SELECT * FROM room WHERE id=? AND clinic_id=? AND active=1',(rid,cid))
    if not c.execute("SELECT 1 FROM schedule WHERE doctor_id=? AND clinic_id=? AND active=1 AND kind='work' AND starts<=? AND ends>=?",(did,cid,starts,ends)).fetchone():raise Error('超出医生有效出诊安排。',409)
    if c.execute("SELECT 1 FROM schedule WHERE doctor_id=? AND active=1 AND kind='leave' AND starts<? AND ends>?",(did,ends,starts)).fetchone():raise Error('医生该时段请假或停诊。',409)
    pad=setting(c,'prepare_minutes',10,cfg);occupied=(datetime.fromisoformat(ends)+timedelta(minutes=pad)).strftime('%Y-%m-%d %H:%M:%S')
    for a in rows(c,"SELECT * FROM appointment WHERE id<>? AND status IN('confirmed','arrived','completed') AND (doctor_id=? OR patient_id=? OR room_id=?)",(exclude,did,pid,rid)):
        patient_overlap=a['patient_id']==pid and a['starts']<ends and a['ends']>starts
        resource_overlap=(a['doctor_id']==did or a['room_id']==rid) and a['starts']<occupied and a['occupied_until']>starts
        if patient_overlap or resource_overlap:raise Error('医生、患者或诊疗位在该区间已有安排。',409)
        if a['doctor_id']==did and a['clinic_id']!=cid:
            buffer=setting(c,'travel_minutes',30,cfg)
            if a['ends']<=starts:gap=(datetime.fromisoformat(starts)-datetime.fromisoformat(a['ends'])).total_seconds()/60
            elif ends<=a['starts']:gap=(datetime.fromisoformat(a['starts'])-datetime.fromisoformat(ends)).total_seconds()/60
            else:gap=-1
            if gap<buffer:raise Error('跨店安排未满足移动缓冲。',409)
    return occupied

def invoice_balance(c,iid):
    i=one(c,'SELECT i.*,iv.total_cents,iv.clinical_revision FROM invoice i JOIN invoice_version iv ON iv.invoice_id=i.id AND iv.number=i.current_version WHERE i.id=?',(iid,))
    allocated=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM allocation WHERE invoice_id=?',(iid,)).fetchone()[0]
    difference=i['total_cents']-allocated
    return {'invoice_id':iid,'total_cents':i['total_cents'],'allocated_cents':allocated,'due_cents':max(difference,0),'overpaid_cents':max(-difference,0),'current_version':i['current_version'],'clinical_revision':i['clinical_revision'],'version':i['version']}
def payment_available(c,payment_id):
    p=one(c,'SELECT * FROM payment WHERE id=?',(payment_id,))
    if p['status']!='verified':return 0
    allocations=c.execute('SELECT COALESCE(SUM(amount_cents),0) FROM allocation WHERE payment_id=?',(payment_id,)).fetchone()[0]
    refunds=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND status='verified'",(payment_id,)).fetchone()[0]
    frozen=c.execute("SELECT COALESCE(SUM(amount_cents),0) FROM refund WHERE payment_id=? AND invoice_id IS NULL AND status IN('approved','failed')",(payment_id,)).fetchone()[0]
    return p['amount_cents']-allocations-refunds-frozen

def distribute(total,weights):
    denom=sum(weights.values())
    if denom<=0:raise Error('分摊基础缺失或为0，请先核实。',409)
    result={k:total*w//denom for k,w in weights.items()};remaining=total-sum(result.values())
    order=sorted(weights,key=lambda k:(-(total*weights[k]%denom),k))
    for k in order[:remaining]:result[k]+=1
    return result

def effective_discount(c,visit_id):
    return c.execute('SELECT COALESCE(SUM(d.amount_cents),0) FROM discount d WHERE d.visit_id=? AND NOT EXISTS(SELECT 1 FROM discount_reversal r WHERE r.discount_id=d.id)',(visit_id,)).fetchone()[0]

def issue_invoice(c,cfg,u,vid,reason='首次出具',public_reason=''):
    v=one(c,'SELECT * FROM visit WHERE id=?',(vid,))
    if not v['confirmed_at']:raise Error('诊疗尚未确认，不能出单。',409)
    ts=rows(c,'SELECT * FROM treatment WHERE visit_id=? AND revision=? ORDER BY id',(vid,v['revision']))
    fee=one(c,'SELECT * FROM fee_revision WHERE visit_id=? AND clinical_revision=? ORDER BY id DESC LIMIT 1',(vid,v['revision']),False)
    if fee:ts=json.loads(fee['lines'])
    gross=sum(x['total_cents'] for x in ts);discount=effective_discount(c,vid)
    if discount>gross:raise Error('现有减免大于更正后的治疗金额，请先核实调整。',409)
    split=distribute(discount,{x['id']:x['total_cents'] for x in ts}) if discount and gross else {}
    lines=[{**x,'discount_cents':split.get(x['id'],0),'net_cents':x['total_cents']-split.get(x['id'],0)} for x in ts]
    total=gross-discount;i=one(c,'SELECT * FROM invoice WHERE visit_id=?',(vid,),False)
    if i:
        old=one(c,'SELECT * FROM invoice_version WHERE invoice_id=? AND number=?',(i['id'],i['current_version']))
        if old['clinical_revision']==v['revision'] and old['total_cents']==total and json.loads(old['lines'])==lines and (not public_reason or old.get('public_reason')==public_reason):return i['id']
        number=i['current_version']+1;c.execute('UPDATE invoice SET current_version=?,version=version+1 WHERE id=?',(number,i['id']));iid=i['id']
    else:
        number=1;iid=add(c,'invoice',number='INV-'+secrets.token_hex(5).upper(),visit_id=vid,first_issued_at=cfg.stamp())
    if not public_reason:
        public_reason='按医生已确认的诊疗明细首次出具。' if number==1 else '已按核准后的诊疗或费用调整，重新核对本版明细与金额。'
    add(c,'invoice_version',invoice_id=iid,number=number,clinical_revision=v['revision'],total_cents=total,lines=js(lines),reason=reason,public_reason=public_reason,actor_id=u['id'],at=cfg.stamp())
    close_tasks(c,cfg,'visit',vid,'billing');return iid

def installment_progress(c,cfg,iid):
    """Use the same approval baseline and net allocations as arrears follow-up."""
    parts=rows(c,'SELECT * FROM installment WHERE invoice_id=? AND active=1 ORDER BY number,id',(iid,))
    balance=invoice_balance(c,iid)
    if not parts:
        archived=bool(c.execute('SELECT 1 FROM installment WHERE invoice_id=?',(iid,)).fetchone())
        return {'status':'needs_replan' if archived and balance['due_cents'] else 'none','items':[],'basis_cents':None,'shortfall_cents':0}
    base=one(c,'SELECT allocated_cents FROM installment_basis WHERE approval_id=?',(parts[0]['approval_id'],),False)
    if not base or len({x['approval_id'] for x in parts})!=1 or balance['total_cents']!=base['allocated_cents']+sum(x['amount_cents'] for x in parts):
        return {'status':'needs_replan','items':[],'basis_cents':base['allocated_cents'] if base else None,'shortfall_cents':0}
    credit=max(balance['allocated_cents']-base['allocated_cents'],0)
    for part in parts:
        covered=min(credit,part['amount_cents']);credit-=covered
        remaining=part['amount_cents']-covered
        part.update(covered_cents=covered,remaining_cents=remaining,
                    progress_status='paid' if not remaining else 'overdue' if part['due_date']<cfg.today() else 'partial' if covered else 'scheduled')
    return {'status':'active','items':parts,'basis_cents':base['allocated_cents'],
            'shortfall_cents':max(base['allocated_cents']-balance['allocated_cents'],0)}

def sync_installments(c,cfg):
    for inv in rows(c,'SELECT DISTINCT invoice_id FROM installment WHERE active=1'):
        iid=inv['invoice_id'];parts=rows(c,'SELECT * FROM installment WHERE invoice_id=? AND active=1 ORDER BY number',(iid,));b=invoice_balance(c,iid)
        base=one(c,'SELECT allocated_cents FROM installment_basis WHERE approval_id=?',(parts[0]['approval_id'],),False)
        if not base:continue
        if b['total_cents']!=base['allocated_cents']+sum(x['amount_cents'] for x in parts):
            c.execute('UPDATE installment SET active=0 WHERE invoice_id=?',(iid,))
            for x in parts:close_tasks(c,cfg,'installment',x['id'],result='账单变更，原分期归档并待重排')
            i=one(c,'SELECT v.patient_id,v.clinic_id FROM invoice i JOIN visit v ON v.id=i.visit_id WHERE i.id=?',(iid,));task(c,cfg,'coordination','账单应收变更，请重新核实剩余分期','invoice',iid,i['patient_id'],i['clinic_id'])
            continue
        for x in installment_progress(c,cfg,iid)['items']:
            paid=x['covered_cents']
            if paid==x['amount_cents']:close_tasks(c,cfg,'installment',x['id'],result='本期应收已由核验资金覆盖')
            else:c.execute("UPDATE task SET status='open',closed_at=NULL,result=?,version=version+1 WHERE source_type='installment' AND source_id=? AND status<>'needs_doctor' AND (status<>'open' OR result<>?)",(f'本期尚需核对{(x["amount_cents"]-paid)/100:.2f}元',x['id'],f'本期尚需核对{(x["amount_cents"]-paid)/100:.2f}元'))

COMMANDS={}
def command(name,roles,fields):
    def wrapper(fn):COMMANDS[name]=(set(roles.split(',')),set(fields.split(',')) if fields else set(),fn);return fn
    return wrapper

def execute_command(db,request,operation,body):
    if operation not in COMMANDS:raise Error('不支持的操作。',404)
    roles,allowed,fn=COMMANDS[operation]
    payload=body['data'];unknown=set(payload)-allowed
    if unknown:raise Error('提交包含未定义字段：'+','.join(sorted(unknown)))
    for field,value in payload.items():
        if (field=='id' or field.endswith('_id')) and value is not None and (type(value)!=int or value<1):raise Error(f'{field} 编号不合法。')
    secret=payload.get('password');clean={k:v for k,v in payload.items() if k!='password'}
    try:h=digest(json.dumps(clean,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False))
    except (TypeError,ValueError):raise Error('业务数据包含无效数值或结构。')
    with db.connect(True) as c:
        u=auth(c,request,True);need(u,*roles)
        old=one(c,'SELECT * FROM command_receipt WHERE key=?',(body['key'],),False)
        if old:
            old_result=json.loads(old['result']);secret_hash=old_result.pop('_secret_hash',None)
            if old['actor_id']!=u['id'] or old['operation']!=operation or old['body_hash']!=h or (secret is not None and not password_matches(secret,secret_hash)):raise Error('请求编号已用于不同提交，请重新核对。',409)
            return {**old_result,'replayed':True}
        if secret is not None:validate_password(db.config,secret)
        result=fn(c,u,Data(payload),db.config) or {'ok':True}
        sync_installments(c,db.config)
        saved={**result,**({'_secret_hash':password_hash(secret)} if secret is not None else {})}
        add(c,'command_receipt',key=body['key'],actor_id=u['id'],operation=operation,body_hash=h,result=js(saved),at=db.config.stamp())
        entity_type='task' if operation=='patient.followup' else 'complaint' if operation=='patient.notice_read' else operation.split('.')[0]
        audit(c,u,operation,entity_type,result.get('id',''),{k:v for k,v in result.items() if k not in ['token','password']},db.config.stamp())
        return result

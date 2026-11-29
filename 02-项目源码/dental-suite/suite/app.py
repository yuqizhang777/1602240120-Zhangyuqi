from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
import base64,csv,io,json,logging,os,secrets,sqlite3,time
from datetime import date,timedelta
from fastapi import FastAPI,Request,Response
from fastapi.responses import JSONResponse,FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,ConfigDict,Field
from .core import *
from . import commands_people,commands_care,commands_ops,finance,commands_extra
from .queries import list_data,detail,dashboard,metrics
from .finance import quarter_report,daily_report
from .maintenance import snapshot,restore_copy,BackupWorker
from .demo_access import catalog
from .patient_workspace import workspace
from .mini_patient import home as mini_patient_home,patient_detail as mini_patient_detail,appointments as mini_patient_appointments
DUMMY=password_hash('dummy-only-for-timing')

class Model(BaseModel):model_config=ConfigDict(extra='forbid')
class Login(Model):username:str=Field(min_length=1,max_length=80);password:str=Field(min_length=1,max_length=150)
class Command(Model):key:str=Field(min_length=8,max_length=100);data:dict=Field(default_factory=dict)
class Password(Model):old_password:str=Field(max_length=150);new_password:str=Field(min_length=12,max_length=150)
class Role(Model):role:str=Field(max_length=30)
class Upload(Model):patient_id:int|None=None;visit_id:int|None=None;plan_id:int|None=None;lab_id:int|None=None;category:str=Field(max_length=30);name:str=Field(min_length=1,max_length=150);content:str=Field(max_length=14000000)

class BodyLimit:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method'] in ['GET','HEAD','OPTIONS']:return await self.app(scope,receive,send)
        maxsize=15_000_000 if scope['path']=='/api/attachments' else 1_000_000;body=bytearray()
        while True:
            msg=await receive()
            if msg['type']=='http.disconnect':return
            body.extend(msg.get('body',b''))
            if len(body)>maxsize:return await JSONResponse({'detail':'提交内容过大。'},status_code=413)(scope,receive,send)
            if not msg.get('more_body',False):break
        sent=False
        async def replay():
            nonlocal sent
            if not sent:sent=True;return {'type':'http.request','body':bytes(body),'more_body':False}
            return await receive()
        return await self.app(scope,replay,send)


def create_app(config=None,backup_worker=False):
    db=DB(config or Config.env());cfg=db.config
    @asynccontextmanager
    async def lifespan(app):
        db.initialize();worker=BackupWorker(db) if backup_worker else None
        if worker:worker.start()
        try:yield
        finally:
            if worker:worker.stop()
    app=FastAPI(title='云栖口腔 · 诊疗协同',version='1.0.0',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None);app.state.db=db;app.add_middleware(BodyLimit)
    @app.exception_handler(Error)
    async def error_handler(request,exc):return JSONResponse({'detail':exc.message},status_code=exc.status)
    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(request,exc):
        logging.getLogger('suite').info('Constraint rejected: %s',exc)
        return JSONResponse({'detail':'记录与当前业务冲突，可能是重复编号、凭据或引用已变化。请刷新核对。'},status_code=409)
    @app.exception_handler(sqlite3.OperationalError)
    async def operation_error(request,exc):
        logging.getLogger('suite').exception('Database error')
        return JSONResponse({'detail':'数据库操作未完成，请稍后重试。'},status_code=503)
    @app.middleware('http')
    async def headers(request,call_next):
        if request.method not in ['GET','HEAD','OPTIONS']:
            origin=request.headers.get('origin')
            if origin:
                try:o=urlsplit(origin)
                except ValueError:return JSONResponse({'detail':'来源格式不正确。'},status_code=403)
                if o.scheme not in ['http','https'] or o.netloc.lower()!=request.headers.get('host','').lower():return JSONResponse({'detail':'请从系统自身页面提交。'},status_code=403)
        r=await call_next(request);r.headers['X-Content-Type-Options']='nosniff';r.headers['Referrer-Policy']='same-origin';r.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; connect-src 'self'"
        if request.url.path.startswith('/api/'):r.headers['Cache-Control']='no-store'
        return r
    @app.get('/api/health')
    def health():
        with db.connect() as c:c.execute('SELECT 1')
        return {'status':'ok','system':'dental-suite','version':'1.0.0'}
    @app.get('/api/demo-accounts')
    def demo_accounts(web:bool=False):
        with db.connect() as c:return catalog(c,cfg,web=web)
    @app.post('/api/login')
    def login(body:Login,request:Request,response:Response):
        now=int(time.time());key=digest((request.client.host if request.client else '')+'|'+body.username.lower());failed=False
        with db.connect(True) as c:
            c.execute('DELETE FROM login_attempt WHERE at<?',(now-300,))
            if c.execute('SELECT COUNT(*) FROM login_attempt WHERE key=?',(key,)).fetchone()[0]>=6:raise Error('尝试次数过多，请5分钟后再试。',429)
            a=one(c,'SELECT * FROM account WHERE username=?',(body.username.strip(),),False);valid=password_matches(body.password,a['password_hash'] if a else DUMMY)
            if not a or not valid or not a['enabled']:add(c,'login_attempt',key=key,at=now);failed=True
            else:
                c.execute('DELETE FROM login_attempt WHERE key=?',(key,));c.execute('DELETE FROM session WHERE expires<=? OR token_hash=?',(now,digest(request.cookies.get('suite_session',''))))
                token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24);role=json.loads(a['roles'])[0];add(c,'session',token_hash=digest(token),account_id=a['id'],role=role,csrf=csrf,expires=now+28800);audit(c,{'id':a['id'],'role':role},'login','account',a['id'],{},cfg.stamp())
        if failed:raise Error('账号或密码不正确，或账号尚未启用。',401)
        response.set_cookie('suite_session',token,httponly=True,secure=cfg.secure,samesite='strict',max_age=28800);return {'csrf':csrf,'must_change':a['must_change']}
    @app.get('/api/me')
    def me(request:Request):
        with db.connect() as c:return auth(c,request,allow_change=True)
    @app.post('/api/logout')
    def logout(request:Request,response:Response):
        with db.connect(True) as c:auth(c,request,True,True);c.execute('DELETE FROM session WHERE token_hash=?',(digest(request.cookies.get('suite_session','')),))
        response.delete_cookie('suite_session',secure=cfg.secure,httponly=True,samesite='strict');return {'ok':True}
    @app.post('/api/password')
    def password(body:Password,request:Request):
        with db.connect(True) as c:
            u=auth(c,request,True,True);a=one(c,'SELECT password_hash FROM account WHERE id=?',(u['id'],));validate_password(cfg,body.new_password)
            if not password_matches(body.old_password,a['password_hash']):raise Error('原密码不正确。',403)
            if password_matches(body.new_password,a['password_hash']):raise Error('新密码不能与原密码相同。')
            c.execute('UPDATE account SET password_hash=?,must_change=0,version=version+1 WHERE id=?',(password_hash(body.new_password),u['id']));c.execute('DELETE FROM session WHERE account_id=?',(u['id'],));audit(c,u,'password.change','account',u['id'],{},cfg.stamp())
        return {'ok':True}
    @app.post('/api/role')
    def role(body:Role,request:Request):
        with db.connect(True) as c:
            u=auth(c,request,True)
            if body.role not in u['roles']:raise Error('未获授权的岗位。',403)
            c.execute('UPDATE session SET role=? WHERE token_hash=?',(body.role,digest(request.cookies.get('suite_session',''))))
        return {'ok':True}
    @app.get('/api/bootstrap')
    def bootstrap(request:Request):
        with db.connect() as c:
            u=auth(c,request);public=['patient','lab'];clinics=rows(c,'SELECT * FROM clinic WHERE active=1');clinics=clinics if u['role'] in ['patient','admin'] else [x for x in clinics if x['id'] in u['clinic_ids']]
            return {'user':u,'now':cfg.stamp(),'demo':one(c,"SELECT value FROM meta WHERE key='demo'")['value']=='1','roles':ROLES,'primary_roles':PRIMARY_ROLES,'role_grants':sorted(ROLE_GRANTS.get(u['role'],{u['role']})),'maintenance_access':maintenance_allowed(c,u),'clinics':clinics,'doctors':rows(c,'SELECT id,name,title,expertise FROM doctor WHERE active=1'),'rooms':rows(c,'SELECT id,clinic_id,name,active FROM room'),'services':rows(c,'SELECT * FROM service WHERE active=1') if u['role']!='lab' else [],'partners':rows(c,'SELECT id,name FROM lab_partner WHERE active=1') if has_role(u,'front','doctor','nurse','manager','operations') else [],'staff':rows(c,'SELECT id,display_name,roles,clinic_ids,doctor_id FROM account WHERE enabled=1 AND patient_id IS NULL AND lab_id IS NULL') if u['role'] not in public else [],'materials':rows(c,'SELECT * FROM material WHERE active=1') if has_role(u,'nurse','doctor','finance','manager') else []}
    @app.get('/api/dashboard')
    def home(request:Request):
        with db.connect() as c:return dashboard(c,auth(c,request),cfg)
    @app.get('/api/mini/home')
    def mini_home(request:Request,patient_id:int=0):
        with db.connect(True) as c:
            u=auth(c,request);result=mini_patient_home(c,u,cfg,patient_id)
            audit(c,u,'read.mini_home','patient',result['selected_patient_id'],{'purpose':'患者端就诊服务'},cfg.stamp())
            return result
    @app.get('/api/mini/detail/{kind}/{id}')
    def mini_detail(kind:str,id:int,request:Request,patient_id:int=0):
        with db.connect(True) as c:
            u=auth(c,request);result=mini_patient_detail(c,u,cfg,kind,id,patient_id)
            audit(c,u,'read.mini_detail',kind,id,{'patient_id':result['patient_id']},cfg.stamp())
            return result
    @app.get('/api/mini/appointments')
    def mini_appointments(request:Request,patient_id:int=0,page:int=1,status:str=''):
        with db.connect() as c:return mini_patient_appointments(c,auth(c,request),cfg,patient_id,page,status)
    @app.get('/api/data/{kind}')
    def data(kind:str,request:Request,q:str='',page:int=1,status:str='',clinic_id:int=0,day:date|None=None,size:int=20,patient_id:int=0):
        with db.connect() as c:return list_data(c,auth(c,request),cfg,kind,q,page,status,clinic_id,str(day) if day else '',size,patient_id)
    @app.get('/api/detail/{kind}/{id}')
    def get_detail(kind:str,id:int,request:Request):
        with db.connect(True) as c:
            u=auth(c,request);result=detail(c,u,cfg,kind,id)
            if kind in ['patient','visit']:audit(c,u,'read.'+kind,kind,id,{'purpose':'当前授权业务调阅'},cfg.stamp())
            return result
    @app.get('/api/patients/{patient_id}/workspace')
    def patient_workspace(patient_id:int,request:Request,section:str='overview',page:int=1):
        with db.connect(True) as c:
            u=auth(c,request);result=workspace(c,u,cfg,patient_id,section,page)
            audit(c,u,'read.patient_workspace','patient',result['patient']['id'],{'section':section},cfg.stamp())
            return result
    @app.post('/api/commands/{operation}')
    def commands(operation:str,body:Command,request:Request):return execute_command(db,request,operation,body.model_dump())
    @app.get('/api/slots')
    def slots(request:Request,patient_id:int,doctor_id:int,clinic_id:int,service_id:int,day:date):
        with db.connect() as c:
            u=auth(c,request);need(u,'front','patient');patient_access(c,u,patient_id,cfg)
            if u['role']!='patient':clinic_scope(u,clinic_id)
            service=one(c,'SELECT * FROM service WHERE id=? AND active=1',(service_id,));result=[]
            for s in rows(c,"SELECT * FROM schedule WHERE doctor_id=? AND clinic_id=? AND active=1 AND kind='work' AND starts>=? AND starts<?",(doctor_id,clinic_id,str(day),str(day+timedelta(days=1)))):
                start=datetime.fromisoformat(s['starts'])
                while start+timedelta(minutes=service['minutes'])<=datetime.fromisoformat(s['ends']):
                    end=start+timedelta(minutes=service['minutes']);rooms=[]
                    if start>cfg.now():
                        for room in rows(c,'SELECT id FROM room WHERE clinic_id=? AND active=1',(clinic_id,)):
                            try:check_slot(c,cfg,doctor_id,patient_id,clinic_id,room['id'],service_id,start.strftime('%Y-%m-%d %H:%M:%S'),end.strftime('%Y-%m-%d %H:%M:%S'));rooms.append(room['id'])
                            except Error:pass
                        if rooms:result.append({'starts':start.strftime('%Y-%m-%d %H:%M:%S'),'ends':end.strftime('%Y-%m-%d %H:%M:%S'),'rooms':rooms})
                    start+=timedelta(minutes=15)
            return result
    @app.get('/api/reports/quarter')
    def quarter_api(request:Request,quarter:date):
        with db.connect() as c:
            u=auth(c,request);need(u,'finance','operations');return quarter_report(c,cfg,u,str(quarter))
    @app.get('/api/reports/daily')
    def daily_api(request:Request,clinic_id:int,day:date):
        with db.connect() as c:
            u=auth(c,request);need(u,'finance','manager');return daily_report(c,cfg,u,clinic_id,str(day))
    @app.get('/api/reports/metrics')
    def metrics_api(request:Request,start:date,end:date):
        if end<=start:raise Error('统计结束日期必须晚于开始日期。')
        with db.connect() as c:return metrics(c,auth(c,request),cfg,str(start),str(end))
    @app.get('/api/export/{kind}')
    def export(kind:str,request:Request,quarter:date|None=None):
        with db.connect(True) as c:
            u=auth(c,request);need(u,'finance','operations','manager')
            if kind=='quarter':
                if not quarter:raise Error('请指定季度。')
                report=quarter_report(c,cfg,u,str(quarter));headers=['门店','医生','收入（分）','用品加工成本（分）','运营费用（分）','净额（分）'];values=[[x['clinic_name'],x['doctor_name'],x['income_cents'],x['supply_cents'],x['operating_cents'],x['net_cents']] for x in report['doctors']];values.append(['状态','存在待核来源' if report['missing'] else '来源已齐；正式结果见审批快照']);values.append(['口径',report['basis']])
            else:raise Error('不支持此导出类型。')
            stream=io.StringIO();writer=csv.writer(stream)
            def safe(x):return "'"+str(x) if isinstance(x,str) and x[:1] in ['=','+','-','@','\t','\r'] else x
            writer.writerow(headers);writer.writerows([[safe(x) for x in row] for row in values]);audit(c,u,'export.'+kind,kind,str(quarter),{'rows':len(values)},cfg.stamp())
        return Response(content=('\ufeff'+stream.getvalue()).encode('utf-8'),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="quarter-report.csv"'})
    def attachment_access(c,u,a):
        if u['role']=='lab':
            if not a['lab_id'] or not c.execute('SELECT 1 FROM lab_order WHERE id=? AND partner_id=?',(a['lab_id'],u['lab_id'])).fetchone() or a['category']!='加工资料':raise Error('无权访问附件。',404)
        else:
            patient_access(c,u,a['patient_id'],cfg)
            if a['visit_id']:visit_access(c,u,a['visit_id'],cfg)
            if a['plan_id']:plan_access(c,u,a['plan_id'],cfg)
            if a['lab_id'] and u['role']!='patient':clinic_scope(u,one(c,'SELECT clinic_id FROM lab_order WHERE id=?',(a['lab_id'],))['clinic_id'])
            if u['role']=='patient' and a['category'] not in ['患者公开','方案确认','费用凭据']:raise Error('附件未对患者公开。',404)
            if u['role'] not in ['doctor','nurse'] and a['category']=='临床资料':raise Error('当前岗位不能调阅临床附件。',403)
    @app.get('/api/attachments')
    def files(request:Request,patient_id:int|None=None,lab_id:int|None=None):
        with db.connect() as c:
            u=auth(c,request)
            if u['role']=='lab':
                if not lab_id or not c.execute('SELECT 1 FROM lab_order WHERE id=? AND partner_id=?',(lab_id,u['lab_id'])).fetchone():raise Error('无权访问加工附件。',404)
                candidates=rows(c,'SELECT * FROM attachment WHERE lab_id=?',(lab_id,))
            else:
                if not patient_id:raise Error('请选择患者。')
                patient_access(c,u,patient_id,cfg);candidates=rows(c,'SELECT * FROM attachment WHERE patient_id=?',(patient_id,))
            result=[]
            for a in candidates:
                try:attachment_access(c,u,a);result.append({k:v for k,v in a.items() if k!='storage_name'})
                except Error:pass
            return result
    @app.post('/api/attachments')
    def upload(body:Upload,request:Request):
        try:raw=base64.b64decode(body.content,validate=True)
        except ValueError:raise Error('附件编码不正确。')
        if len(raw)>10*1024*1024 or not raw:raise Error('附件应为不超过10MB的PDF/JPEG/PNG。')
        mime,ext=('application/pdf','.pdf') if raw.startswith(b'%PDF-') else ('image/png','.png') if raw.startswith(b'\x89PNG\r\n\x1a\n') else ('image/jpeg','.jpg') if raw.startswith(b'\xff\xd8\xff') else (None,None)
        if not mime:raise Error('仅支持PDF、PNG和JPEG内容。')
        if body.category not in ['临床资料','患者公开','方案确认','加工资料','费用凭据']:raise Error('附件类别无效。')
        target=None
        try:
            with db.connect(True) as c:
                u=auth(c,request,True);need(u,'doctor','front','nurse','finance','lab')
                if u['role']=='lab':
                    if not body.lab_id:raise Error('加工机构上传须关联委托。')
                    x=one(c,'SELECT * FROM lab_order WHERE id=? AND partner_id=?',(body.lab_id,u['lab_id']))
                    if body.patient_id is not None and x['patient_id']!=body.patient_id or body.category!='加工资料':raise Error('加工附件归属错误。')
                    body.patient_id=x['patient_id']
                else:patient_access(c,u,body.patient_id,cfg)
                if body.visit_id and visit_access(c,u,body.visit_id,cfg)['patient_id']!=body.patient_id:raise Error('就诊归属不一致。')
                if body.plan_id and plan_access(c,u,body.plan_id,cfg)['patient_id']!=body.patient_id:raise Error('方案归属不一致。')
                if body.lab_id:
                    x=one(c,'SELECT * FROM lab_order WHERE id=?',(body.lab_id,))
                    if x['patient_id']!=body.patient_id:raise Error('加工单归属不一致。')
                    if u['role']!='lab':clinic_scope(u,x['clinic_id'])
                    if u['role']=='doctor' and x['doctor_id']!=u['doctor_id']:raise Error('只能维护本人委托的加工资料。',403)
                if u['role'] in ['front','finance'] and body.category=='临床资料':raise Error('当前岗位不能上传临床资料。',403)
                name=secrets.token_hex(20)+ext;target=cfg.files/name;target.write_bytes(raw)
                aid=add(c,'attachment',patient_id=body.patient_id,visit_id=body.visit_id,plan_id=body.plan_id,lab_id=body.lab_id,category=body.category,name=Path(body.name.replace('\\','/')).name,mime=mime,storage_name=name,sha256=digest(raw),bytes=len(raw),actor_id=u['id'],at=cfg.stamp());audit(c,u,'attachment.upload','attachment',aid,{'category':body.category,'bytes':len(raw)},cfg.stamp())
            return {'id':aid}
        except Exception:
            if target and target.exists():target.unlink()
            raise
    @app.get('/api/attachments/{id}')
    def download(id:int,request:Request):
        with db.connect(True) as c:
            u=auth(c,request);a=one(c,'SELECT * FROM attachment WHERE id=?',(id,));attachment_access(c,u,a);audit(c,u,'attachment.download','attachment',id,{},cfg.stamp())
        path=cfg.files/a['storage_name']
        if not path.is_file():raise Error('附件文件暂不可用，请联系维护人员。',404)
        return FileResponse(path,filename=a['name'],media_type=a['mime'])
    @app.get('/api/backups')
    def backups(request:Request):
        with db.connect() as c:need_maintenance(c,auth(c,request));return rows(c,'SELECT * FROM backup_run ORDER BY id DESC LIMIT 100')
    @app.post('/api/backups')
    def backup(request:Request):
        with db.connect() as c:u=auth(c,request,True);need_maintenance(c,u)
        return snapshot(db,u)
    @app.get('/api/backups/{name}')
    def backup_download(name:str,request:Request):
        with db.connect() as c:need_maintenance(c,auth(c,request));one(c,'SELECT id FROM backup_run WHERE name=?',(name,))
        if not re.fullmatch(r'suite-\d{8}-\d{6}-[a-f0-9]{8}\.zip',name):raise Error('备份名不合法。')
        path=cfg.database.parent/'backups'/name
        if not path.is_file():raise Error('备份文件不存在。',404)
        return FileResponse(path,filename=name,media_type='application/zip')
    @app.post('/api/backups/{name}/restore-copy')
    def restore(name:str,request:Request):
        with db.connect() as c:u=auth(c,request,True);need_maintenance(c,u)
        result=restore_copy(db,name)
        with db.connect(True) as c:audit(c,u,'backup.restore_copy','backup',name,result,cfg.stamp())
        return result
    app.mount('/media',StaticFiles(directory=ROOT/'web/assets'),name='media');app.mount('/assets',StaticFiles(directory=ROOT/'web/build/assets',check_dir=False),name='assets')
    @app.get('/')
    def index():
        path=ROOT/'web/build/index.html'
        if not path.is_file():return JSONResponse({'detail':'请先构建前端。'},status_code=503)
        return FileResponse(path,headers={'Cache-Control':'no-cache'})
    @app.get('/favicon.ico')
    def favicon():return Response(status_code=204)
    return app

app=create_app(backup_worker=os.getenv('SUITE_BACKUP_WORKER','1')=='1')

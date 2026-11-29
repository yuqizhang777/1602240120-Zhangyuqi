import sys,shutil
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
from suite.app import create_app
from suite.core import Config,DB,DEFAULT_PASSWORD,one,add,js

@pytest.fixture(scope='session')
def template(tmp_path_factory):
    path=tmp_path_factory.mktemp('baseline')/'suite.sqlite';db=DB(Config(path,fixed_now=datetime(2026,11,7,11,30)))
    db.initialize()
    return path

class Harness:
    def __init__(self,app):self.app=app;self.db=app.state.db;self.clients={};self.serial=0
    def as_user(self,name):
        if name not in self.clients:
            client=TestClient(self.app);r=client.post('/api/login',json={'username':name,'password':DEFAULT_PASSWORD});assert r.status_code==200,r.text
            client.headers['X-CSRF-Token']=r.json()['csrf'];self.clients[name]=client
        return self.clients[name]
    def get(self,name,path,status=200):
        r=self.as_user(name).get('/api'+path);assert r.status_code==status,r.text;return r.json()
    def cmd(self,name,op,data,status=200,key=None):
        self.serial+=1;r=self.as_user(name).post('/api/commands/'+op,json={'key':key or f'test-{self.serial:09d}','data':data});assert r.status_code==status,(op,r.status_code,r.text);return r.json()
    def one(self,table,id):
        with self.db.connect() as c:return one(c,'SELECT * FROM '+table+' WHERE id=?',(id,))
    def sql(self,sql,args=()):
        with self.db.connect(True) as c:return c.execute(sql,args).fetchall()
    def booking(self,pid=3,did=1,cid=1,rid=1,start='2026-11-08 09:00:00',sid=1,stage=None):
        return self.cmd('frontdesk','appointment.request',{'patient_id':pid,'doctor_id':did,'clinic_id':cid,'room_id':rid,'service_id':sid,'stage_id':stage,'starts':start,'minutes':30,'reason':'回归测试预约','channel':'电话'})['id']
    def confirm(self,aid,rid=1,status=200):return self.cmd('frontdesk','appointment.confirm',{'id':aid,'version':self.one('appointment',aid)['version'],'room_id':rid,'notice':'已核对'},status)
    def unpaid(self,pid=1,amount=100000,service_day='2026-11-07 10:00:00',did=1,cid=1):
        # A separately inserted historical fixture; the actual editing/confirmation flow is tested below.
        with self.db.connect(True) as c:
            v=add(c,'visit',patient_id=pid,doctor_id=did,clinic_id=cid,arrived_at=service_day,started_at=service_day,ended_at=service_day,confirmed_at=service_day,status='confirmed',revision=1)
            add(c,'treatment',visit_id=v,revision=1,service_id=1,tooth='全口',quantity_milli=1000,unit_cents=amount,label='测试治疗',unit='次',total_cents=amount,at=service_day)
        i=self.cmd('frontdesk','invoice.issue',{'visit_id':v})['id'];return v,i

@pytest.fixture
def h(template,tmp_path):
    path=tmp_path/'suite.sqlite';shutil.copy2(template,path);app=create_app(Config(path,fixed_now=datetime(2026,11,7,11,30)))
    with TestClient(app):
        harness=Harness(app);yield harness
        for c in harness.clients.values():c.close()

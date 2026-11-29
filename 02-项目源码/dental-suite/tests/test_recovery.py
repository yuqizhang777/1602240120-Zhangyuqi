import sqlite3,json
from pathlib import Path
import pytest
from suite.core import DB,Config,Error
from suite.maintenance import snapshot
from suite.runtime import instance_lock
from restore_data import activate

def test_offline_restore_preserves_rollback_and_revokes_sessions(template,tmp_path):
    import shutil
    path=tmp_path/'database.sqlite';shutil.copy2(template,path);db=DB(Config(path));db.initialize()
    backup=snapshot(db)
    with db.connect(True) as c:c.execute("UPDATE patient SET name='RECENT CHANGE' WHERE id=1")
    result=activate(path,backup['name']);assert result['status']=='activated'
    with db.connect() as c:assert c.execute('SELECT name FROM patient WHERE id=1').fetchone()[0]=='林晓';assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    with sqlite3.connect(result['rollback_database']) as c:assert c.execute('SELECT name FROM patient WHERE id=1').fetchone()[0]=='RECENT CHANGE'
    assert Path(result['rollback_database']).exists()

def test_restore_refuses_live_data_directory(template,tmp_path):
    import shutil
    path=tmp_path/'database.sqlite';shutil.copy2(template,path);db=DB(Config(path));db.initialize();backup=snapshot(db)
    with instance_lock(path):
        with pytest.raises(RuntimeError):activate(path,backup['name'])

def test_first_password_change_and_reenable_approval(h):
    a=h.cmd('admin','account.create',{'username':'test_new','display_name':'临时前台','password':'IndependentPass123!','roles':['front'],'clinic_ids':[1],'reason':'测试新账号'})
    h.cmd('operations','approval.decide',{'id':a['approval_id'],'version':1,'accept':True,'note':'岗位核实'})
    from fastapi.testclient import TestClient
    c=TestClient(h.app);r=c.post('/api/login',json={'username':'test_new','password':'IndependentPass123!'});assert r.status_code==200 and r.json()['must_change']
    c.headers['X-CSRF-Token']=r.json()['csrf'];assert c.get('/api/dashboard').status_code==403
    assert c.post('/api/password',json={'old_password':'IndependentPass123!','new_password':'MyOwnPassword123!'}).status_code==200
    assert c.get('/api/dashboard').status_code==401
    assert c.post('/api/login',json={'username':'test_new','password':'MyOwnPassword123!'}).status_code==200
    assert c.get('/api/dashboard').status_code==200

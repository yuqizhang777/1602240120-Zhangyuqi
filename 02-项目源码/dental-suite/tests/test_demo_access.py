from suite.core import DEFAULT_PASSWORD,password_hash,add,js

def test_public_catalog_lists_only_predeclared_demo_accounts(h):
    from fastapi.testclient import TestClient
    client=TestClient(h.app);r=client.get('/api/demo-accounts');assert r.status_code==200
    data=r.json();assert data['enabled'] and len(data['accounts'])==14 and len(data['groups'])==4
    assert len({a['username'] for a in data['accounts']})==14
    assert all(a['password']==DEFAULT_PASSWORD for a in data['accounts'])
    assert 'password_hash' not in r.text and 'csrf' not in r.text and not client.cookies
    with h.db.connect(True) as c:add(c,'account',username='new_private_user',display_name='后来建立的人员',password_hash=password_hash(DEFAULT_PASSWORD),roles=js(['front']),clinic_ids=js([1]))
    assert 'new_private_user' not in client.get('/api/demo-accounts').text

def test_changed_and_disabled_credentials_are_not_advertised(h):
    from fastapi.testclient import TestClient
    client=TestClient(h.app);client.get('/api/demo-accounts') # Warm the default-password cache.
    secret='ChangedPrivate2026!'
    h.sql('UPDATE account SET password_hash=?,version=version+1 WHERE username=?',(password_hash(secret),'admin'))
    h.sql("UPDATE account SET enabled=0 WHERE username='finance'")
    r=client.get('/api/demo-accounts');data=r.json();a={a['username']:a for a in data['accounts']}
    assert a['admin']['password'] is None and a['admin']['state']=='changed'
    assert a['finance']['password'] is None and a['finance']['state']=='disabled'
    assert secret not in r.text and len(a)==14

def test_catalog_disabled_outside_local_demo_mode(h):
    from fastapi.testclient import TestClient
    client=TestClient(h.app)
    h.db.config.demo=False;assert client.get('/api/demo-accounts').json()=={'enabled':False,'accounts':[],'groups':[]}
    h.db.config.demo=True;h.db.config.secure=True;assert not client.get('/api/demo-accounts').json()['enabled']
    h.db.config.secure=False;h.sql("UPDATE meta SET value='0' WHERE key='demo'");assert not client.get('/api/demo-accounts').json()['enabled']

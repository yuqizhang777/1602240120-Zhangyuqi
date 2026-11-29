from .core import *

def upgrade_patient_portal(c,cfg):
    columns={r[1] for r in c.execute('PRAGMA table_info(invoice_version)')}
    if 'public_reason' not in columns:
        c.execute("ALTER TABLE invoice_version ADD COLUMN public_reason TEXT NOT NULL DEFAULT ''")
    c.execute('''CREATE TABLE IF NOT EXISTS patient_read_receipt(
        account_id INTEGER NOT NULL REFERENCES account,
        patient_id INTEGER NOT NULL REFERENCES patient,
        kind TEXT NOT NULL CHECK(kind='complaint'),
        record_id INTEGER NOT NULL REFERENCES complaint,
        version INTEGER NOT NULL CHECK(version>0),read_at TEXT NOT NULL,
        PRIMARY KEY(account_id,patient_id,kind,record_id))''')

def upgrade_workspaces(c,cfg):
    """An additive, once-only upgrade; patient, clinical and money rows stay intact."""
    account_columns={r[1] for r in c.execute('PRAGMA table_info(account)')}
    if 'maintenance_access' not in account_columns:
        c.execute('ALTER TABLE account ADD COLUMN maintenance_access INTEGER NOT NULL DEFAULT 0')
        # Preserve existing explicit technical administrators. The merged business
        # role never receives backup/password-recovery privileges by inheritance.
        c.execute("UPDATE account SET maintenance_access=1 WHERE roles LIKE '%\"admin\"%'")
    columns={r[1] for r in c.execute('PRAGMA table_info(lab_event)')}
    if 'source' not in columns:c.execute("ALTER TABLE lab_event ADD COLUMN source TEXT NOT NULL DEFAULT 'direct'")
    if 'source_reference' not in columns:c.execute("ALTER TABLE lab_event ADD COLUMN source_reference TEXT NOT NULL DEFAULT ''")
    if c.execute("SELECT 1 FROM meta WHERE key='workspaces_v2'").fetchone():return
    demo=one(c,"SELECT value FROM meta WHERE key='demo'",required=False)
    if demo and demo['value']=='1':
        a=one(c,"SELECT id,roles,doctor_id,patient_id,lab_id FROM account WHERE username='admin'",required=False)
        if a and json.loads(a['roles'])==['admin'] and not any(a[k] for k in ['doctor_id','patient_id','lab_id']):
            c.execute('UPDATE account SET roles=?,version=version+1 WHERE id=?',(js(['clinic_admin']),a['id']))
            c.execute("UPDATE session SET role='clinic_admin' WHERE account_id=? AND role='admin'",(a['id'],))
            audit(c,None,'system.workspace_upgrade','account',a['id'],{'from':['admin'],'to':['clinic_admin'],'scope':'合并预置管理工作台，保留原门店范围与独立审批'},cfg.stamp())
    c.execute("INSERT INTO meta VALUES('workspaces_v2','1')")

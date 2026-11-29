"""Offline restore activation preserves the full previous directory for rollback."""
from pathlib import Path
from datetime import datetime
import argparse,json,os,shutil,socket,sqlite3,sys,tempfile
from suite.core import Config,DB,Error,digest
from suite.maintenance import snapshot,restore_copy
from suite.runtime import instance_lock

def activate(database,backup_name):
    database=Path(database).resolve();db=DB(Config(database));cfg=db.config
    if not database.is_file():raise Error('Current database does not exist.')
    with instance_lock(database):
        with db.connect() as c:backup_records=[dict(r) for r in c.execute('SELECT * FROM backup_run')]
        restored=restore_copy(db,backup_name);copy=Path(restored['database']);stamp=datetime.now().strftime('%Y%m%d-%H%M%S');rollback=database.parent/('before-restore-'+stamp)
        rollback.mkdir();source=sqlite3.connect(database);dest=sqlite3.connect(rollback/database.name)
        try:source.backup(dest)
        finally:dest.close();source.close()
        if cfg.files.exists():shutil.copytree(cfg.files,rollback/'attachments')
        staged=database.parent/('restore-staged-'+stamp);staged.mkdir();shutil.copy2(copy,staged/database.name)
        attachments=copy.parent/'attachments';shutil.copytree(attachments,staged/'attachments') if attachments.exists() else (staged/'attachments').mkdir()
        try:
            # All database connections are closed. Old contents remain in rollback.
            for suffix in ['-wal','-shm']:
                f=Path(str(database)+suffix)
                if f.exists():f.unlink()
            shutil.copy2(staged/database.name,database)
            old_files=database.parent/('attachments-before-'+stamp)
            if cfg.files.exists():cfg.files.replace(old_files)
            (staged/'attachments').replace(cfg.files)
            with db.connect() as c:
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or c.execute('PRAGMA foreign_key_check').fetchall():raise Error('Activated database failed verification.')
            with db.connect(True) as c:
                for b in backup_records:c.execute('INSERT OR IGNORE INTO backup_run(name,sha256,bytes,created_by,at,kind) VALUES(?,?,?,NULL,?,?)',(b['name'],b['sha256'],b['bytes'],b['at'],b['kind']))
                c.execute('INSERT INTO audit(action,entity_type,entity_id,detail,at) VALUES(?,?,?,?,?)',('backup.offline_activate','backup',backup_name,json.dumps({'rollback':str(rollback)},ensure_ascii=False),cfg.stamp()))
            info={'status':'activated','database':str(database),'rollback_database':str(rollback/database.name),'backup':backup_name,'sessions':'revoked'}
        except Exception:
            shutil.copy2(rollback/database.name,database)
            if cfg.files.exists():shutil.rmtree(cfg.files)
            if (rollback/'attachments').exists():shutil.copytree(rollback/'attachments',cfg.files)
            raise
        finally:shutil.rmtree(staged,ignore_errors=True)
        (database.parent/('restore-receipt-'+stamp+'.json')).write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8');return info

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Stop the server first. Activate a verified local backup while retaining rollback copies.');p.add_argument('--backup',required=True);p.add_argument('--database',default=str(Config.env().database));p.add_argument('--activate',action='store_true');args=p.parse_args()
    if not args.activate:raise SystemExit('Use the in-app restore-copy check first; --activate is required for an offline switch.')
    try:print(json.dumps(activate(args.database,args.backup),ensure_ascii=False,indent=2))
    except (Error,RuntimeError,OSError) as e:raise SystemExit('Restore refused: '+getattr(e,'message',str(e)))

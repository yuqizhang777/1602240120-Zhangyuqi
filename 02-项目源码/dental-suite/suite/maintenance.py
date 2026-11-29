from .core import *
import shutil,tempfile,zipfile,threading,logging


def snapshot(db,actor=None):
    cfg=db.config;folder=cfg.database.parent/'backups';folder.mkdir(exist_ok=True);name='suite-'+cfg.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(4)+'.zip';target=folder/name
    with tempfile.TemporaryDirectory(prefix='suite-backup-') as td:
        temp=Path(td)/'database.sqlite';src=sqlite3.connect(cfg.database);dest=sqlite3.connect(temp)
        try:
            src.backup(dest)
            if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or dest.execute('PRAGMA foreign_key_check').fetchall():raise Error('数据库一致性检查未通过。',409)
            referenced=dest.execute('SELECT storage_name,sha256 FROM attachment').fetchall()
        finally:dest.close();src.close()
        partial=folder/(name+'.partial')
        try:
            with zipfile.ZipFile(partial,'w',zipfile.ZIP_DEFLATED) as z:
                z.write(temp,'database.sqlite');z.writestr('manifest.json',js({'system':'dental-suite','version':1,'at':cfg.stamp()}))
                for filename,h in referenced:
                    f=cfg.files/filename
                    if not f.is_file() or digest(f.read_bytes())!=h:raise Error('附件缺失或摘要不符，备份未完成。',409)
                    z.write(f,'attachments/'+filename)
            with zipfile.ZipFile(partial) as z:
                if z.testzip() is not None:raise Error('压缩包校验失败。',409)
            partial.replace(target)
        finally:
            if partial.exists():partial.unlink()
    info={'name':name,'sha256':digest(target.read_bytes()),'bytes':target.stat().st_size}
    with db.connect(True) as c:
        add(c,'backup_run',**info,created_by=actor['id'] if actor else None,at=cfg.stamp(),kind='manual' if actor else 'auto');audit(c,actor,'backup.create','backup',name,info,cfg.stamp())
    return info


def restore_copy(db,name):
    if not re.fullmatch(r'suite-\d{8}-\d{6}-[0-9a-f]{8}\.zip',name):raise Error('备份文件名不合法。',404)
    src=db.config.database.parent/'backups'/name
    if not src.is_file():raise Error('未找到该备份。',404)
    with db.connect() as c:record=one(c,'SELECT sha256 FROM backup_run WHERE name=?',(name,))
    if digest(src.read_bytes())!=record['sha256']:raise Error('备份摘要不符，已拒绝恢复。',409)
    parent=db.config.database.parent/'restore-copies';parent.mkdir(exist_ok=True);target=parent/('restore-'+secrets.token_hex(5));target.mkdir()
    try:
        with zipfile.ZipFile(src) as z:
            if z.testzip() is not None:raise Error('备份压缩文件损坏。')
            for info in z.infolist():
                parts=Path(info.filename).parts
                if info.file_size>100_000_000 or '..' in parts or '\\' in info.filename or info.filename.startswith('/') or ':' in info.filename:raise Error('备份内容不符合约定。')
                if info.filename not in ['database.sqlite','manifest.json'] and not info.filename.startswith('attachments/'):raise Error('备份包含未定义内容。')
            z.extractall(target)
        c=sqlite3.connect(target/'database.sqlite')
        try:
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or c.execute('PRAGMA foreign_key_check').fetchall():raise Error('恢复副本数据库校验失败。')
            if c.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]!='1':raise Error('不支持该数据库版本。')
            for filename,h in c.execute('SELECT storage_name,sha256 FROM attachment'):
                p=target/'attachments'/filename
                if not p.is_file() or digest(p.read_bytes())!=h:raise Error('恢复副本附件校验失败。')
            c.execute('DELETE FROM session');c.commit()
        finally:c.close()
        return {'folder':target.name,'database':str(target/'database.sqlite'),'message':'隔离恢复副本已通过校验，原数据仍在使用。正式切换请停机后使用恢复工具。'}
    except Exception:
        shutil.rmtree(target);raise

class BackupWorker:
    def __init__(self,db):self.db=db;self.stop_event=threading.Event();self.thread=threading.Thread(target=self.run,daemon=True,name='suite-backup')
    def start(self):self.thread.start()
    def stop(self):self.stop_event.set();self.thread.join(timeout=3)
    def run(self):
        while not self.stop_event.wait(60):
            try:
                with self.db.connect() as c:
                    last=one(c,'SELECT at FROM backup_run ORDER BY id DESC LIMIT 1',required=False);hours=setting(c,'backup_hours',1,self.db.config)
                if not last or (self.db.config.now()-datetime.fromisoformat(last['at'])).total_seconds()>=hours*3600:snapshot(self.db)
            except Exception:logging.getLogger('suite').exception('Automatic backup failed')

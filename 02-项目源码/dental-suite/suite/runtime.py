"""One writer service per local data directory, shared with offline restore."""
from contextlib import contextmanager
from pathlib import Path
import os

@contextmanager
def instance_lock(database):
    folder=Path(database).resolve().parent;folder.mkdir(parents=True,exist_ok=True)
    handle=open(folder/'server.lock','a+b')
    if handle.tell()==0:handle.write(b'0');handle.flush()
    handle.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except (OSError,BlockingIOError):
        handle.close();raise RuntimeError('This data directory is in use. Stop its server before starting another instance or restoring data.')
    try:yield
    finally:
        handle.seek(0)
        if os.name=='nt':msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
        else:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)
        handle.close()

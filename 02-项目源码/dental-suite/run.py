from pathlib import Path
import os,sys,socket
ROOT=Path(__file__).resolve().parent
if __name__=='__main__':
    os.chdir(ROOT)
    if sys.version_info<(3,12):raise SystemExit('Python 3.12 or newer is required.')
    import uvicorn
    host=os.getenv('SUITE_HOST','127.0.0.1');port=int(os.getenv('SUITE_PORT','8100'))
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:s.bind((host,port))
        except OSError:raise SystemExit(f'Port {port} is already occupied. Existing services were not changed.')
    from suite.core import Config
    from suite.runtime import instance_lock
    import logging
    from logging.handlers import RotatingFileHandler
    logs=Config.env().database.parent/'logs';logs.mkdir(parents=True,exist_ok=True)
    handler=RotatingFileHandler(logs/'system.log',maxBytes=2_000_000,backupCount=5,encoding='utf-8');handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'));logging.getLogger('suite').addHandler(handler)
    with instance_lock(Config.env().database):
        print(f'Yunqi Dental Workspace: http://localhost:{port}/',flush=True)
        if os.getenv('SUITE_OPEN_BROWSER')=='1':
            import threading,time,urllib.request,webbrowser
            def open_ready():
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(30):
                    try:
                        with opener.open(f'http://127.0.0.1:{port}/api/health',timeout=1) as response:
                            if response.status==200:webbrowser.open(f'http://localhost:{port}/');return
                    except OSError:time.sleep(.5)
            threading.Thread(target=open_ready,daemon=True).start()
        uvicorn.run('suite.app:app',host=host,port=port,workers=1,proxy_headers=False,access_log=False)

import asyncio
import base64
from contextlib import asynccontextmanager, closing
import hashlib
import json
import os
import re
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from suite.core import DB, Config, validate_password
from suite.app import create_app
from .service import DurableDemo
from .state import Workspace

import httpx

async def storage(op, **data):
    url=os.environ["YUNQI_STORE_URL"]
    headers={"x-yunqi-key":os.environ["YUNQI_STORE_KEY"]}
    async with httpx.AsyncClient(timeout=20,headers=headers) as client:
        async def call(operation, values):
            response=await client.post(url,json=dict(op=operation,**values))
            response.raise_for_status()
            return response.json()
        if op=="commit":
            items=list(data["blocks"].items())
            for i in range(0,len(items),6):
                await asyncio.gather(*(call("put",{"blocks":dict(items[j:j+2])}) for j in range(i,min(i+6,len(items)),2)))
            data["blocks"]={}
        return await call(op,data)

class DocumentDemo(DurableDemo):
    @asynccontextmanager
    async def lifespan(self, _):
        pw = os.environ["SUITE_PASSWORD"]
        validate_password(Config(secure=True), pw)
        if len(pw)<16:
            raise ValueError("Administrator password too short")
        try:
            yield
        finally:
            self.discard()

    async def __call__(self, scope, receive, send):
        if scope["path"] == "/api/health":
            from starlette.responses import JSONResponse
            try:
                async with self.transaction():
                    pass
                res = JSONResponse({"status":"ok","system":"dental-suite"})
            except Exception as exc:
                detail = str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith("cloud storage ") else type(exc).__name__
                res = JSONResponse({"status":"unavailable","component":detail},status_code=503)
            return await res(scope,receive,send)
        return await super().__call__(scope,receive,send)

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            try:
                head = await storage("read")
                rev, before = head["revision"], head["manifest"]
                if not self.workspace or self.workspace.revision != rev:
                    self.discard()
                    w = self.workspace = Workspace()
                    if rev and "suite.sqlite" not in before:
                        raise RuntimeError("Missing saved database")
                    for name, ids in before.items():
                        dest=(w.root/name).resolve()
                        if not dest.is_relative_to(w.root) or dest==w.root:
                            raise ValueError("Invalid stored path")
                        dest.parent.mkdir(parents=True,exist_ok=True)
                        with dest.open("wb") as f:
                            for offset in range(0,len(ids),2):
                                group=ids[offset:offset+2]
                                pieces=await storage("get",ids=group)
                                for ident in group:
                                    raw=base64.b64decode(pieces[ident],validate=True)
                                    if hashlib.sha256(raw).hexdigest()!=ident:
                                        raise ValueError("Corrupt stored block")
                                    f.write(raw)
                    DB(w.cfg).initialize()
                    self.inner=create_app(w.cfg,backup_worker=False)
                yield
                w=self.workspace
                with closing(sqlite3.connect(w.cfg.database)) as db:
                    if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                        raise RuntimeError("Checkpoint busy")
                known={v for ids in before.values() for v in ids}
                manifest, blocks={}, {}
                for path in w.files():
                    ids=[]
                    with path.open("rb") as f:
                        while raw:=f.read(32*1024):
                            ident=hashlib.sha256(raw).hexdigest()
                            ids.append(ident)
                            if ident not in known:
                                blocks[ident]=base64.b64encode(raw).decode()
                    manifest[path.relative_to(w.root).as_posix()]=ids
                if manifest!=before:
                    rev=await storage("commit",revision=rev,manifest=manifest,blocks=blocks)
                w.revision=rev
            except BaseException:
                self.discard()
                raise

demo=DocumentDemo()
app=FastAPI(lifespan=demo.lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.mount("/",demo)

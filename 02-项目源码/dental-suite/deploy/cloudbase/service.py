"""Course demonstration entry point for Tencent CloudBase Run."""
import asyncio
from contextlib import asynccontextmanager
import json
from datetime import datetime
import logging
import os
import tempfile

from fastapi import FastAPI
from starlette.responses import JSONResponse
from suite.app import create_app
from suite.core import Config, DB, one, setting, validate_password
from suite.maintenance import snapshot
from .state import Workspace, connection, prepare_schema

log = logging.getLogger("uvicorn.error")


class DurableDemo:
    def __init__(self):
        self.workspace = None
        self.inner = None
        self.lock = asyncio.Lock()
        self.static = create_app(backup_worker=False)

    def discard(self):
        if self.workspace:
            self.workspace.close()
        self.workspace = None
        self.inner = None

    @asynccontextmanager
    async def lifespan(self, _):
        pw = os.environ["SUITE_PASSWORD"]
        validate_password(Config(secure=True), pw)
        if len(pw) < 16:
            raise ValueError("SUITE_PASSWORD must be at least 16 characters")
        prepare_schema()
        async with self.transaction():
            pass
        try:
            yield
        finally:
            self.discard()

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            try:
                with connection() as conn, conn.cursor() as cur:
                    cur.execute("SELECT revision, manifest FROM yunqi_demo_state WHERE id=1 FOR UPDATE")
                    revision, raw = cur.fetchone()
                    previous = json.loads(raw)
                    if not self.workspace or self.workspace.revision != revision:
                        self.discard()
                        self.workspace = Workspace()
                        self.workspace.load(cur, revision, previous)
                        self.inner = create_app(self.workspace.cfg, backup_worker=False)
                    yield
                    version = self.workspace.save(cur, revision, previous)
                    conn.commit()
                    self.workspace.revision = version
            except BaseException:
                self.discard()
                raise

    def backup_if_due(self):
        # A sleeping instance cannot run timers. Use the next business request.
        db = DB(self.workspace.cfg)
        with db.connect() as c:
            last = one(c, "SELECT at FROM backup_run ORDER BY id DESC LIMIT 1", required=False)
            hours = setting(c, "backup_hours", 1, db.config)
        if not last or (db.config.now() - datetime.fromisoformat(last["at"])).total_seconds() >= hours * 3600:
            snapshot(db)

    async def __call__(self, scope, receive, send):
        path = scope["path"]
        if path in {"/", "/favicon.ico"} or path.startswith(("/media/", "/assets/")):
            return await self.static(scope, receive, send)
        # Delay headers (including login cookies) until the shared state commits.
        # Spooling also keeps large attachment downloads out of process memory.
        with tempfile.SpooledTemporaryFile(max_size=262144) as body:
            start = None
            async def collect(message):
                nonlocal start
                if message["type"] == "http.response.start":
                    start = message
                elif message["type"] == "http.response.body":
                    body.write(message.get("body", b""))
            try:
                async with self.transaction():
                    if scope["path"] != "/api/health":
                        self.backup_if_due()
                    await self.inner(scope, receive, collect)
                    if start is None:
                        raise RuntimeError("Missing response headers")
            except Exception:
                log.exception("Cloud request could not commit")
                return await JSONResponse({"detail": "云端存储暂时不可用，请稍后重试。"},
                                          status_code=503)(scope, receive, send)
            await send(start)
            body.seek(0)
            while chunk := body.read(65536):
                await send({"type": "http.response.body", "body": chunk, "more_body": True})
            await send({"type": "http.response.body", "body": b""})


demo = DurableDemo()
app = FastAPI(lifespan=demo.lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/", demo)

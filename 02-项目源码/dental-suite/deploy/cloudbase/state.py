"""Durable state for the single-clinic-course demo on disposable CloudBase instances.

Business SQL executes in the existing SQLite engine. One InnoDB transaction per
API request fences all replicas and publishes changed blocks before acknowledging
the response. A new instance can reconstruct the database, documents and backups.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import ssl
import tempfile

import pymysql

from suite.core import Config, DB

CHUNK = 256 * 1024


def connection():
    # CloudBase's MySQL internal endpoint is configured as a private service.
    # If a CA is supplied we also verify the server's certificate and hostname.
    cafile = os.environ.get("YUNQI_MYSQL_CA")
    return pymysql.connect(
        host=os.environ["YUNQI_MYSQL_HOST"], user=os.environ["YUNQI_MYSQL_USER"],
        password=os.environ["YUNQI_MYSQL_PASSWORD"], database=os.environ["YUNQI_MYSQL_DATABASE"],
        port=int(os.getenv("YUNQI_MYSQL_PORT", "3306")), charset="utf8mb4",
        ssl=ssl.create_default_context(cafile=cafile) if cafile else None,
        connect_timeout=5, read_timeout=35, write_timeout=35, autocommit=False,
    )


def prepare_schema():
    with connection() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS yunqi_demo_state (
            id INT PRIMARY KEY, revision BIGINT NOT NULL, manifest LONGTEXT NOT NULL
        ) ENGINE=InnoDB""")
        cur.execute("""CREATE TABLE IF NOT EXISTS yunqi_demo_blocks (
            digest CHAR(64) CHARACTER SET ascii PRIMARY KEY, payload MEDIUMBLOB NOT NULL
        ) ENGINE=InnoDB""")
        cur.execute("INSERT IGNORE INTO yunqi_demo_state VALUES (1, 0, '{}')")
        conn.commit()


class Workspace:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="yunqi-")
        self.root = Path(self.temp.name)
        self.cfg = Config(database=self.root / "suite.sqlite", demo=True, secure=True,
                          password=os.environ["SUITE_PASSWORD"])
        self.revision = None

    def close(self):
        self.temp.cleanup()

    def load(self, cur, revision, manifest):
        if self.revision == revision:
            return
        for name, hashes in manifest.items():
            target = (self.root / name).resolve()
            if not target.is_relative_to(self.root) or target == self.root:
                raise ValueError("Invalid durable file path")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("wb") as f:
                for digest in hashes:
                    cur.execute("SELECT payload FROM yunqi_demo_blocks WHERE digest=%s", (digest,))
                    row = cur.fetchone()
                    if not row or hashlib.sha256(row[0]).hexdigest() != digest:
                        raise ValueError("Damaged durable state")
                    f.write(row[0])
        if revision and not self.cfg.database.is_file():
            raise ValueError("Missing durable database")
        DB(self.cfg).initialize()

    def files(self):
        yield self.cfg.database
        for name in ("attachments", "backups", "restore-copies"):
            yield from (f for f in (self.root / name).rglob("*") if f.is_file())

    def save(self, cur, revision, previous):
        # No worker/SQLite connection can write while the request guard is held.
        with sqlite3.connect(self.cfg.database) as local:
            if local.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise RuntimeError("SQLite checkpoint busy")
        known = {h for parts in previous.values() for h in parts}
        current = {}
        inserted = set()
        for f in self.files():
            parts = []
            with f.open("rb") as stream:
                while block := stream.read(CHUNK):
                    digest = hashlib.sha256(block).hexdigest()
                    if digest not in known and digest not in inserted:
                        cur.execute("INSERT INTO yunqi_demo_blocks VALUES (%s,%s)", (digest, block))
                        inserted.add(digest)
                    parts.append(digest)
            current[f.relative_to(self.root).as_posix()] = parts
        if current == previous:
            return revision
        used = {h for parts in current.values() for h in parts}
        cur.execute("UPDATE yunqi_demo_state SET revision=%s, manifest=%s WHERE id=1",
                    (revision + 1, json.dumps(current)))
        for stale in known - used:
            cur.execute("DELETE FROM yunqi_demo_blocks WHERE digest=%s", (stale,))
        return revision + 1

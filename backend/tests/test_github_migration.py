"""0009 preserves every existing table byte-for-byte at logical row level."""

import os
from pathlib import Path
import sqlite3
import subprocess
import sys


def test_additive_upgrade_preserves_existing_data(tmp_path):
    dbfile = tmp_path / "preservation.db"
    env = {
        **os.environ,
        "DATABASE_URL": "sqlite:///" + str(dbfile),
        "GITHUB_ENABLED": "false",
    }
    backend = Path(__file__).resolve().parents[1]

    def run(*args):
        r = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr

    run("upgrade", "0008")
    with sqlite3.connect(dbfile) as db:
        db.execute(
            "INSERT INTO users (id,email,password_hash,email_verified) VALUES ('u','synthetic@example.test','unchanged-hash',1)"
        )
        db.execute(
            "INSERT INTO records (id,kind,data,version,created_at,updated_at) VALUES ('p','projects','{\"name\":\"Preserved\"}',7,'2026-12-01','2026-12-02')"
        )
        tables = [
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if r[0] != "alembic_version"
        ]
        columns = {t: ",".join(r[1] for r in db.execute("PRAGMA table_info(" + t + ")")) for t in tables}
        before = {t: db.execute("SELECT " + columns[t] + " FROM " + t).fetchall() for t in tables}
    run("upgrade", "head")
    run("check")
    with sqlite3.connect(dbfile) as db:
        assert {
            t: db.execute("SELECT " + columns[t] + " FROM " + t).fetchall() for t in tables
        } == before
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            == "0010"
        )

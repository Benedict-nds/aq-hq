"""Rehearse upgrade of an existing task without changing its identity or version."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_existing_tasks_remain_top_level_and_preserve_data(tmp_path):
    path = tmp_path / "upgrade.db"
    env = {**os.environ, "DATABASE_URL": "sqlite:///" + str(path)}
    backend = Path(__file__).resolve().parents[1]

    def run(*args):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr

    run("upgrade", "0007")
    old = {
        "project_id": "p",
        "title": "Existing task",
        "status": "todo",
        "dependencies": [],
        "estimate_hours": "12.50",
    }
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO records (id,kind,data,version,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            ("existing", "tasks", json.dumps(old), 7, "2026-11-01", "2026-11-02"),
        )
    run("upgrade", "head")
    run("check")
    with sqlite3.connect(path) as db:
        row = db.execute(
            "SELECT id,data,version,created_at,updated_at,deleted_at FROM records"
        ).fetchone()
        assert row[0] == "existing" and json.loads(row[1]) == {
            **old,
            "parent_task_id": None,
        }
        assert row[2:] == (7, "2026-11-01", "2026-11-02", None)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

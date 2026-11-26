"""Create a consistent private SQLite backup without overwriting a file."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4
from sqlalchemy.engine import make_url

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
from app.config import settings


def main():
    url = make_url(settings().database_url)
    if url.get_backend_name() != "sqlite":
        raise SystemExit("Use managed PostgreSQL backups or pg_dump for this database")
    source = Path(url.database).resolve(strict=True)
    directory = root / ".venv" / "aq-backups"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    destination = directory / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid4().hex[:8]
        + ".db"
    )
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with (
        sqlite3.connect(f"file:{source}?mode=ro", uri=True) as src,
        sqlite3.connect(destination) as dst,
    ):
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Backup integrity check failed; do not use it")
        counts = {
            table: dst.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
            for table in (
                "users",
                "records",
                "proposals",
                "audit",
                "comments",
                "workspaces",
                "memberships",
                "project_access",
                "oauth_identities",
                "capacity_links",
                "invitations",
                "mention_notifications",
                "email_tokens",
                "email_delivery_status",
                "email_dispatches",
                "email_send_budgets",
                "invitation_requests",
            )
            if dst.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
        }
    print(
        json.dumps(
            {"backup": str(destination), "row_counts": counts, "integrity": "ok"}
        )
    )


if __name__ == "__main__":
    main()

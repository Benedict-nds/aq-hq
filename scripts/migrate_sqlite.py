"""Copy a frozen SQLite backup into an EMPTY, migrated PostgreSQL database.

Run from backend with SOURCE_SQLITE_PATH and TARGET_DATABASE_URL in the local
process environment. Credentials and data are never printed. No overwrite mode.
"""

import hashlib
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import create_engine, select, func, text
from app.models import (
    ReferenceNumber,
    User,
    Record,
    Proposal,
    Audit,
    Comment,
    Workspace,
    Membership,
    ProjectAccess,
    OAuthIdentity,
    CapacityLink,
    Invitation,
    MentionNotification,
    EmailDispatch,
    EmailSendBudget,
    InvitationRequest,
    GitHubIdentity, GitHubFlow, GitHubRepository, GitHubCommand, GitHubDelivery, GitHubTaskLink, GitHubNotice,
)

TABLES = [
    model.__table__
    for model in (
        ReferenceNumber,
        Workspace,
        User,
        Record,
        Membership,
        ProjectAccess,
        OAuthIdentity,
        CapacityLink,
        Comment,
        Proposal,
        Audit,
        Invitation,
        MentionNotification,
        EmailDispatch,
        EmailSendBudget,
        InvitationRequest,
    GitHubIdentity, GitHubFlow, GitHubRepository, GitHubCommand, GitHubDelivery, GitHubTaskLink, GitHubNotice,
    )
]


def digest(rows):
    def normalize(value):
        if isinstance(value, datetime):
            return (
                value.replace(tzinfo=value.tzinfo or timezone.utc)
                .astimezone(timezone.utc)
                .isoformat()
            )
        raise TypeError("Unsupported database value")

    return hashlib.sha256(
        json.dumps(
            rows, sort_keys=True, default=normalize, separators=(",", ":")
        ).encode()
    ).hexdigest()


def transfer(source, target):
    if source.dialect.name != "sqlite" or target.dialect.name != "postgresql":
        raise ValueError("Expected a SQLite snapshot and PostgreSQL target")
    with source.connect() as src, target.begin() as dst:
        src.execute(text("PRAGMA query_only=ON"))
        dst.execute(text("SELECT pg_advisory_xact_lock(1095848273)"))
        if dst.scalar(text("SELECT version_num FROM alembic_version")) != "0010":
            raise ValueError("Run target migrations first")
        if src.scalar(text("SELECT version_num FROM alembic_version")) != "0010":
            raise ValueError("Upgrade the source snapshot first")
        for model in (GitHubIdentity, GitHubFlow, GitHubRepository, GitHubCommand, GitHubDelivery, GitHubTaskLink, GitHubNotice):
            table = model.__table__
            if src.scalar(select(func.count()).select_from(table)) or dst.scalar(select(func.count()).select_from(table)):
                raise ValueError("GitHub integration data requires a separately reviewed migration; refusing to omit or replay it")
        for table in TABLES:
            if table.name == "workspaces":
                seeds = list(dst.execute(select(table.c.id)).scalars())
                if seeds not in ([], ["workspace"]):
                    raise ValueError(
                        "Target must contain only the empty migration workspace seed"
                    )
            elif dst.scalar(select(func.count()).select_from(table)):
                raise ValueError("Target must be empty; refusing to overwrite data")
        # Revision 0005 creates this configuration-only seed even on an empty DB.
        # Remove it only AFTER every persistent-data table was proven empty.
        dst.execute(Workspace.__table__.delete())
        counts = {}
        for table in TABLES:
            rows = [
                dict(r)
                for r in src.execute(
                    select(table).order_by(*table.primary_key.columns)
                ).mappings()
            ]
            if rows:
                if table.name == "comments":
                    roots = [r for r in rows if r["parent_id"] is None]
                    replies = [r for r in rows if r["parent_id"] is not None]
                    if roots:
                        dst.execute(table.insert(), roots)
                    if replies:
                        dst.execute(table.insert(), replies)
                else:
                    dst.execute(table.insert(), rows)
            copied = [
                dict(r)
                for r in dst.execute(
                    select(table).order_by(*table.primary_key.columns)
                ).mappings()
            ]
            if digest(rows) != digest(copied):
                raise ValueError("Copy verification failed; rolling back all changes")
            counts[table.name] = len(rows)
        dst.execute(text("SELECT setval(pg_get_serial_sequence('reference_numbers', 'id'), COALESCE((SELECT MAX(id) FROM reference_numbers), 1), EXISTS(SELECT 1 FROM reference_numbers))"))
    return counts


def main():
    source_path = Path(os.environ["SOURCE_SQLITE_PATH"]).resolve(strict=True)
    target_url = os.environ["TARGET_DATABASE_URL"]
    if target_url.startswith(("postgres://", "postgresql://")):
        target_url = "postgresql+psycopg://" + target_url.split("://", 1)[1]
    source = create_engine("sqlite:///file:" + str(source_path) + "?mode=ro&uri=true")
    target = create_engine(target_url, hide_parameters=True)
    try:
        print(json.dumps({"verified_row_counts": transfer(source, target)}))
    except Exception:
        # Driver errors can contain credential-bearing DSNs or record data.
        raise SystemExit(
            "Migration failed; transaction rolled back. Check connectivity, target schema and empty-target requirement locally."
        ) from None
    finally:
        source.dispose()
        target.dispose()


if __name__ == "__main__":
    main()

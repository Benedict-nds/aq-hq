"""Exercise additive migration with populated self-referencing comment threads."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_populated_sqlite_upgrade_and_downgrade_preserve_domain_data(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "migration.db"
    env = {**os.environ, "DATABASE_URL": "sqlite:///" + str(path)}

    def alembic(*args):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr

    alembic("upgrade", "0004")
    stamp = "2026-11-24 12:00:00.000000"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute(
            "INSERT INTO users VALUES ('owner','owner@example.com','synthetic-unusable-password-hash')"
        )
        db.execute(
            "INSERT INTO records VALUES ('project','projects',?,1,?,?)",
            (json.dumps({"name": "Preserve me"}), stamp, stamp),
        )
        for cid, parent in [("root", None), ("reply", "root")]:
            db.execute(
                "INSERT INTO comments (id,record_id,record_kind,parent_id,author_type,author_user_id,content,version,created_at,updated_at) VALUES (?,'project','projects',?,'owner','owner',?,1,?,?)",
                (cid, parent, cid + " content", stamp, stamp),
            )
        op = [
            {
                "kind": "projects",
                "action": "update",
                "record_id": "project",
                "expected_version": 1,
                "data": {"name": "Future"},
            }
        ]
        db.execute(
            "INSERT INTO proposals VALUES ('proposal','legacy-key','Preserve pending proposal',?,'pending',NULL,1,?)",
            (json.dumps(op), stamp),
        )
        record_columns = ",".join(r[1] for r in db.execute("PRAGMA table_info(records)"))
        record = db.execute("SELECT " + record_columns + " FROM records").fetchall()
        comments = db.execute(
            "SELECT id,parent_id,content,version FROM comments ORDER BY id"
        ).fetchall()
    alembic("upgrade", "head")
    alembic("check")
    with sqlite3.connect(path) as db:
        assert (
            db.execute(
                "SELECT id,kind,data,version,created_at,updated_at FROM records"
            ).fetchall()
            == record
        )
        assert db.execute("SELECT deleted_at FROM records").fetchall() == [(None,)]
        assert (
            db.execute(
                "SELECT id,parent_id,content,version FROM comments ORDER BY id"
            ).fetchall()
            == comments
        )
        assert db.execute("SELECT user_id,role,status FROM memberships").fetchone() == (
            "owner",
            "owner",
            "active",
        )
        assert db.execute(
            "SELECT initiating_user_id,request_key,status FROM proposals"
        ).fetchone() == ("owner", "legacy-key", "pending")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    alembic("downgrade", "0004")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT " + record_columns + " FROM records").fetchall() == record
        assert (
            db.execute(
                "SELECT id,parent_id,content,version FROM comments ORDER BY id"
            ).fetchall()
            == comments
        )
    alembic("upgrade", "head")
    alembic("check")


def test_postgres_copy_preserves_membership_identity_comments_and_seed(tmp_path):
    import importlib.util
    from uuid import uuid4
    import pytest
    from sqlalchemy import create_engine, text, select
    from sqlalchemy.orm import Session
    from app.db import engine, Base
    from app.models import (
        Workspace,
        User,
        Record,
        Membership,
        ProjectAccess,
        OAuthIdentity,
        Comment,
        Invitation,
        MentionNotification,
    )

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-only copy rehearsal")
    schema = "aq_copy_" + uuid4().hex
    source = create_engine(
        "sqlite:///" + str(tmp_path / "source.db"), hide_parameters=True
    )
    target = None
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE SCHEMA " + schema)
    try:
        target = create_engine(
            engine.url,
            connect_args={"options": "-c search_path=" + schema},
            hide_parameters=True,
        )
        for dbengine in (source, target):
            Base.metadata.create_all(dbengine)
            with dbengine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
                    )
                )
                connection.execute(text("INSERT INTO alembic_version VALUES ('0010')"))
        with Session(source) as db:
            db.add(Workspace(id="workspace", name="Preserved workspace"))
            user = User(
                email="copy@example.test",
                password_hash="synthetic-unusable-hash",
                email_verified=True,
            )
            db.add(user)
            db.flush()
            record = Record(kind="projects", data={"name": "Copied project"})
            db.add(record)
            db.flush()
            member = Membership(user_id=user.id, role="owner", status="active")
            db.add(member)
            db.flush()
            db.add(ProjectAccess(membership_id=member.id, project_id=record.id))
            db.add(
                OAuthIdentity(
                    issuer="https://copy.example/",
                    subject="auth0|copy",
                    user_id=user.id,
                )
            )
            root = Comment(
                record_kind="projects",
                record_id=record.id,
                author_type="owner",
                author_user_id=user.id,
                initiating_user_id=user.id,
                content="Root",
            )
            db.add(root)
            db.flush()
            reply = Comment(
                record_kind="projects",
                record_id=record.id,
                parent_id=root.id,
                author_type="agent",
                initiating_user_id=user.id,
                content="Agent reply",
            )
            db.add(reply)
            db.flush()
            db.add(MentionNotification(user_id=user.id, comment_id=reply.id))
            db.add(
                Invitation(
                    token_hash="a" * 64,
                    email="invite@example.test",
                    role="member",
                    project_ids=[record.id],
                    expires_at=2000000000,
                    created_by=user.id,
                )
            )
            root_id, reply_id = root.id, reply.id
            parent_task = Record(
                kind="tasks",
                data={
                    "project_id": record.id,
                    "title": "Parent",
                    "parent_task_id": None,
                },
            )
            db.add(parent_task)
            db.flush()
            child_task = Record(
                kind="tasks",
                data={
                    "project_id": record.id,
                    "title": "Child",
                    "parent_task_id": parent_task.id,
                },
            )
            from app.models import now

            deleted_task = Record(
                kind="tasks",
                data={
                    "project_id": record.id,
                    "title": "Deleted",
                    "parent_task_id": None,
                },
                deleted_at=now(),
            )
            db.add_all([child_task, deleted_task])
            db.flush()
            parent_id, child_id, deleted_id = (
                parent_task.id,
                child_task.id,
                deleted_task.id,
            )
            db.commit()
        with Session(target) as db:
            db.add(Workspace(id="workspace", name="Empty migration seed"))
            db.commit()
        spec = importlib.util.spec_from_file_location(
            "aq_copy_test",
            Path(__file__).resolve().parents[2] / "scripts/migrate_sqlite.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        counts = module.transfer(source, target)
        assert (
            counts["comments"] == 2
            and counts["memberships"] == 1
            and counts["oauth_identities"] == 1
        )
        with Session(target) as db:
            assert db.get(Workspace, "workspace").name == "Preserved workspace"
            assert db.get(Comment, reply_id).parent_id == root_id
            assert db.scalar(select(User)).email_verified
            assert db.get(Record, child_id).data["parent_task_id"] == parent_id
            assert db.get(Record, deleted_id).deleted_at is not None
        with pytest.raises(ValueError, match="empty"):
            module.transfer(source, target)
    finally:
        source.dispose()
        if target:
            target.dispose()
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP SCHEMA " + schema + " CASCADE")

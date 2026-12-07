import json
from time import time
from secrets import token_hex, token_urlsafe

import jwt
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.config import Settings, settings
from app.db import SessionLocal, engine
from app.models import User, OwnerSession, LoginBucket
from app.security import passwords, issue_token
from app.main import app
from app.mcp.http import HttpSettings, create_app


def production(**overrides):
    values = dict(
        _env_file=None,
        environment="production",
        public_app_url="https://aq.company",
        auth0_callback_url="https://aq.company/api/auth/oauth/callback",
        database_url="postgresql+psycopg://aq:unused@localhost/aq",
        jwt_secret=token_urlsafe(48),
        agent_api_key=token_urlsafe(48),
        owner_email="owner@aq.company",
        cors_origins="https://aq.company",
        allowed_hosts="aq.company,127.0.0.1",
    )
    return Settings(**{**values, **overrides})


def test_production_configuration_fails_closed(monkeypatch):
    assert production().environment == "production"
    for overrides in (
        dict(database_url="sqlite:///aq.db"),
        dict(allowed_hosts="*"),
        dict(allowed_hosts="*.company"),
        dict(allowed_hosts="aq.company,"),
        dict(api_url="https://public.example/api"),
        dict(cors_origins="http://aq.company"),
        dict(cors_origins="https://aq.company/path"),
        dict(jwt_secret="x" * 64),
        dict(owner_email="owner@aetherqore.local"),
    ):
        with pytest.raises(ValidationError):
            production(**overrides)
    config = production()
    assert "owner_password" not in config.model_dump()
    assert "bootstrap_owner_password" not in config.model_dump()
    monkeypatch.setattr("app.mcp.http.settings", lambda: config)
    with pytest.raises(ValueError, match="requires OAuth"):
        create_app(
            HttpSettings(_env_file=None, auth_mode="tunnel", tunnel_token=token_hex(32))
        )


def test_server_logout_revokes_token(client, owner, agent):
    assert client.get("/api/auth/me", headers=owner).status_code == 200
    assert client.post("/api/auth/logout", headers=agent).status_code == 403
    assert client.post("/api/auth/logout", headers=owner).status_code == 200
    assert client.get("/api/auth/me", headers=owner).status_code == 401
    with SessionLocal() as db:
        assert db.scalar(select(OwnerSession)) is None


def test_other_database_user_does_not_become_owner(client):
    with SessionLocal.begin() as db:
        user = User(
            email="another@example.com",
            password_hash=passwords.hash("synthetic-long-password"),
        )
        db.add(user)
        db.flush()
        token = issue_token(user, db)
    assert (
        client.get(
            "/api/auth/me", headers={"Authorization": "Bearer " + token}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": user.email, "password": "synthetic-long-password"},
        ).status_code
        == 401
    )


def test_owner_token_expiry_and_legacy_tokens_rejected(client, owner):
    claims = jwt.decode(
        owner["Authorization"][7:],
        settings().jwt_secret,
        algorithms=["HS256"],
        audience="aq-workspace",
        issuer="aq-workspace",
    )
    for replacement in (
        {**claims, "exp": int(time()) - 1},
        {k: v for k, v in claims.items() if k != "jti"},
    ):
        token = jwt.encode(replacement, settings().jwt_secret, algorithm="HS256")
        assert (
            client.get(
                "/api/auth/me", headers={"Authorization": "Bearer " + token}
            ).status_code
            == 401
        )


def test_health_headers_limits_and_private_errors(client, monkeypatch):
    from app import main

    live = client.get("/api/health")
    assert live.json() == {"status": "ok"}
    assert len(live.headers["x-request-id"]) == 32
    assert live.headers["cache-control"] == "no-store"
    monkeypatch.setattr(main, "readiness", lambda: False)
    assert client.get("/api/ready").status_code == 503
    monkeypatch.setattr(main, "readiness", lambda: True)
    assert client.get("/api/ready").status_code == 200
    assert (
        client.get("/api/health", headers={"Host": "attacker.example"}).status_code
        == 400
    )
    secret = "never-echo-this-password"
    r = client.post("/api/auth/login", json={"password": secret})
    assert r.status_code == 422 and secret not in r.text
    assert (
        client.post(
            "/api/auth/login", content=b"x" * (settings().max_body_bytes + 1)
        ).status_code
        == 413
    )
    # Unknown paths and query strings never reach application access logs.
    from app.operations import OperationalMiddleware
    from starlette.testclient import TestClient

    async def explode(scope, receive, send):
        raise RuntimeError(secret)

    isolated = TestClient(OperationalMiddleware(explode), raise_server_exceptions=False)
    r = isolated.get("/?token=" + secret)
    assert r.status_code == 500 and secret not in r.text


def test_shared_throttling_ignores_spoofed_forwarding(client, monkeypatch):
    # These requests must share one fixed window, even when CI crosses a minute.
    monkeypatch.setattr("app.security.time", lambda: 179.99)
    for _ in range(10):
        assert (
            client.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": token_hex(8)},
                json={"email": "missing", "password": "wrong"},
            ).status_code
            == 401
        )
    r = client.post("/api/auth/login", json={"email": "missing", "password": "wrong"})
    assert r.status_code == 429 and r.headers["retry-after"] == "60"
    with SessionLocal() as db:
        buckets = db.scalars(select(LoginBucket)).all()
        assert len(buckets) == 2 and all("missing" not in b.key for b in buckets)


def test_shared_throttling_resets_at_minute_boundary(client, monkeypatch):
    from fastapi import HTTPException
    from app.security import throttle_login

    clock = [179.99]
    monkeypatch.setattr("app.security.time", lambda: clock[0])
    with SessionLocal() as db:
        for _ in range(10):
            throttle_login(db, "synthetic-client", "missing")
        with pytest.raises(HTTPException) as denied:
            throttle_login(db, "synthetic-client", "missing")
        assert denied.value.status_code == 429
        assert denied.value.headers["Retry-After"] == "60"

        clock[0] = 180.0
        # A new minute permits exactly ten attempts again, then blocks the next.
        for _ in range(10):
            throttle_login(db, "synthetic-client", "missing")
        with pytest.raises(HTTPException) as denied:
            throttle_login(db, "synthetic-client", "missing")
        assert denied.value.status_code == 429
        buckets = db.scalars(select(LoginBucket)).all()
        assert len(buckets) == 2
        assert all(bucket.window == 3 and bucket.attempts == 11 for bucket in buckets)


@pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="Requires disposable PostgreSQL"
)
def test_concurrent_cross_record_dependency_validation(client, owner):
    from concurrent.futures import ThreadPoolExecutor

    project = client.post(
        "/api/records/projects", headers=owner, json={"name": "Synthetic concurrency"}
    ).json()
    tasks = [
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={"project_id": project["id"], "title": str(n)},
        ).json()
        for n in range(2)
    ]

    def update(n):
        task = tasks[n]
        return client.put(
            "/api/records/tasks/" + task["id"],
            headers=owner,
            json={
                "expected_version": task["version"],
                "data": {**task["data"], "dependencies": [tasks[1 - n]["id"]]},
            },
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(update, [0, 1])) == [200, 422]


@pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="Requires disposable PostgreSQL"
)
def test_concurrent_proposal_retry_and_approval_apply_once(client, owner, agent):
    from concurrent.futures import ThreadPoolExecutor

    payload = {
        "request_key": "synthetic-race",
        "explanation": "Synthetic retry race",
        "operations": [
            {"kind": "projects", "action": "create", "data": {"name": "Exactly once"}}
        ],
    }

    def propose(_):
        r = client.post("/api/proposals", headers=agent, json=payload)
        assert r.status_code == 201
        return r.json()["id"]

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(propose, [0, 1]))
    assert ids[0] == ids[1]

    def approve(_):
        r = client.post(f"/api/proposals/{ids[0]}/approved", headers=owner)
        assert r.status_code == 200
        return r.json()["result"][0]["id"]

    with ThreadPoolExecutor(2) as pool:
        saved = list(pool.map(approve, [0, 1]))
    assert saved[0] == saved[1]
    assert len(client.get("/api/records/projects", headers=owner).json()) == 1
    entries = client.get("/api/audit", headers=owner).json()
    assert len([e for e in entries if e["action"] == "projects.create"]) == 1


def test_owner_password_rotation_revokes_sessions_and_audits_without_secrets(
    client, owner
):
    from app.owner_password import rotate
    from app.models import Audit

    with SessionLocal.begin() as db:
        with pytest.raises(ValueError, match="incorrect"):
            rotate(db, "wrong", "synthetic-new-long-credential")
    assert client.get("/api/auth/me", headers=owner).status_code == 200
    with SessionLocal.begin() as db:
        rotate(db, "test-owner-password", "synthetic-new-long-credential")
    assert client.get("/api/auth/me", headers=owner).status_code == 401
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "owner@example.com", "password": "test-owner-password"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={
                "email": "owner@example.com",
                "password": "synthetic-new-long-credential",
            },
        ).status_code
        == 200
    )
    with SessionLocal() as db:
        audit = db.scalar(select(Audit).where(Audit.action == "owner.password_changed"))
        assert audit.detail == {"sessions_revoked": True}
        assert "credential" not in json.dumps(audit.detail)

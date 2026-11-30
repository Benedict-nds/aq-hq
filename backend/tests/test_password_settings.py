"""Synthetic accounts only; no real credential changes or email deliveries."""

import json
from time import time
import pytest
from sqlalchemy import select
from app.db import SessionLocal
from app.models import User, Membership, OAuthIdentity, Audit, EmailToken, OwnerSession
from app.security import passwords, issue_token
from test_team import join
from test_native_auth import delivery, invite, raw_token, submit


def change(client, headers, current="test-owner-password", new="eight888", **extra):
    return client.post(
        "/api/auth/password/change",
        headers=headers,
        json={
            "current_password": current,
            "new_password": new,
            "password_confirmation": new,
            **extra,
        },
    )


@pytest.mark.parametrize("role", ["owner", "member", "viewer"])
def test_all_roles_change_only_their_password_and_revoke_all_sessions(
    client, owner, agent, role
):
    if role == "owner":
        headers = owner
        email = "owner@example.com"
        current = "test-owner-password"
        with SessionLocal() as db:
            user = db.scalar(select(User))
            uid = user.id
    else:
        account = join(client, owner, role + "@example.test", [], role)
        headers = account["headers"]
        email = role + "@example.test"
        current = "original native password"
        uid = account["uid"]
        with SessionLocal.begin() as db:
            user = db.get(User, uid)
            user.password_hash = passwords.hash(current)
            user.local_password_enabled = True
            user.email_verified = True
    with SessionLocal.begin() as db:
        second = issue_token(db.get(User, uid), db)
        db.add(
            EmailToken(
                token_hash="f" * 64,
                purpose="reset",
                email=email,
                user_id=uid,
                expires_at=int(time()) + 600,
            )
        )
        links = [
            (x.id, x.issuer, x.subject, x.enabled)
            for x in db.scalars(select(OAuthIdentity))
        ]
        memberships = [
            (x.id, x.user_id, x.role, x.status, x.agent_enabled, x.agent_epoch)
            for x in db.scalars(select(Membership))
        ]
    result = change(client, headers, current, " ab cd  ")
    assert result.status_code == 200, result.text
    assert "Sign in" in result.json()["message"]
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert (
        client.get(
            "/api/auth/me", headers={"Authorization": "Bearer " + second}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": email, "password": current}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": email, "password": " ab cd  "}
        ).status_code
        == 200
    )
    with SessionLocal() as db:
        assert [
            (x.id, x.issuer, x.subject, x.enabled)
            for x in db.scalars(select(OAuthIdentity))
        ] == links
        assert [
            (x.id, x.user_id, x.role, x.status, x.agent_enabled, x.agent_epoch)
            for x in db.scalars(select(Membership))
        ] == memberships
        assert db.scalar(select(EmailToken)).used_at
        entry = db.scalar(
            select(Audit).where(Audit.action == "account.password_changed")
        )
        assert entry.record_id == uid and entry.detail["sessions_revoked"] is True
        assert "password" not in json.dumps(entry.detail) and "hash" not in json.dumps(
            entry.detail
        )
        assert " ab cd  " not in json.dumps(entry.detail)


def test_incorrect_current_confirmation_target_injection_and_no_auth(
    client, owner, agent
):
    with SessionLocal() as db:
        original = db.scalar(select(User)).password_hash
    assert change(client, {}, new="eight888").status_code == 401
    assert change(client, agent).status_code == 403
    assert change(client, owner, "wrong").status_code == 400
    assert change(client, owner, password_confirmation="different").status_code == 422
    assert change(client, owner, user_id="another-user").status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(User)).password_hash == original
    assert client.get("/api/auth/me", headers=owner).status_code == 200
    assert change(client, owner, new="seven77").status_code == 422
    assert change(client, owner, new="eight888").status_code == 200


@pytest.mark.parametrize("status", ["suspended", "removed"])
def test_inactive_members_cannot_change_password(client, owner, status):
    account = join(client, owner, status + "@example.test", [], "viewer")
    with SessionLocal.begin() as db:
        db.get(Membership, account["mid"]).status = status
    assert change(client, account["headers"]).status_code in (401, 403)


def test_password_change_has_independent_throttle(client, owner, monkeypatch):
    from app import security

    fixed = time()
    monkeypatch.setattr(security, "time", lambda: fixed)
    for _ in range(5):
        assert change(client, owner, "wrong").status_code == 400
    assert change(client, owner, "wrong").status_code == 429
    assert client.get("/api/auth/me", headers=owner).status_code == 200


@pytest.mark.parametrize("purpose", ["enrollment", "reset", "establish"])
def test_eight_character_boundary_for_every_token_flow(
    client, owner, delivery, purpose
):
    if purpose == "enrollment":
        token = invite(client, owner, "boundary@example.test", "viewer")
        assert (
            client.post(
                "/api/auth/enrollment/request",
                json={"email": "boundary@example.test", "invitation_token": token},
            ).status_code
            == 202
        )
    else:
        email = "owner@example.com"
        if purpose == "establish":
            with SessionLocal.begin() as db:
                user = db.scalar(select(User))
                user.local_password_enabled = False
                user.password_hash = ""
        assert (
            client.post("/api/auth/password/forgot", json={"email": email}).status_code
            == 202
        )
    token = raw_token(delivery)
    assert submit(client, token, "seven77").status_code == 422
    response = submit(client, token, "abcdefgh")
    assert response.status_code == 200, response.text
    email = "boundary@example.test" if purpose == "enrollment" else "owner@example.com"
    assert (
        client.post(
            "/api/auth/login", json={"email": email, "password": "abcdefgh"}
        ).status_code
        == 200
    )


def test_bootstrap_and_cli_share_eight_character_policy(client, owner):
    from app.bootstrap import validate_credentials
    from app.owner_password import rotate

    assert (
        validate_credentials("owner@example.com", "abcdefgh", "owner@example.com")
        == "owner@example.com"
    )
    assert (
        validate_credentials("owner@example.com", "        ", "owner@example.com")
        == "owner@example.com"
    )
    with SessionLocal.begin() as db:
        with pytest.raises(ValueError):
            rotate(db, "test-owner-password", "seven77")
        rotate(db, "test-owner-password", "abcdefgh")
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "owner@example.com", "password": "abcdefgh"},
        ).status_code
        == 200
    )


def test_password_changes_are_not_mcp_operations(client, agent):
    response = client.post(
        "/api/proposals",
        headers=agent,
        json={
            "request_key": "no-password-proposal",
            "explanation": "This must never change a password",
            "operations": [
                {
                    "kind": "account",
                    "action": "update",
                    "record_id": "another-account",
                    "expected_version": 1,
                    "data": {"password": "abcdefgh"},
                }
            ],
        },
    )
    assert response.status_code == 422


def test_existing_short_password_can_still_log_in_without_forced_change(client, owner):
    with SessionLocal.begin() as db:
        user = db.scalar(select(User))
        user.password_hash = passwords.hash("oldpass")
    response = client.post(
        "/api/auth/login", json={"email": "owner@example.com", "password": "oldpass"}
    )
    assert response.status_code == 200
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    assert change(client, headers, "oldpass", "seven77").status_code == 422
    assert change(client, headers, "oldpass", "abcdefgh").status_code == 200


def test_concurrent_changes_cannot_reuse_a_revoked_session(client, owner):
    from concurrent.futures import ThreadPoolExecutor
    from app.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL concurrent account changes")
    with ThreadPoolExecutor(2) as executor:
        results = list(
            executor.map(lambda _: change(client, owner).status_code, [0, 1])
        )
    assert sorted(results) == [200, 401]

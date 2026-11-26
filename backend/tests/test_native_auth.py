from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import time
from urllib.parse import urlsplit
import smtplib
import pytest
from sqlalchemy import select, func
from app import mail, members, access
from app.config import settings
from app.db import SessionLocal
from app.models import (
    User,
    Membership,
    OAuthIdentity,
    Invitation,
    EmailToken,
    OwnerSession,
    EmailDeliveryStatus,
    Audit,
)
from app.security import issue_token

PW = "Personal account passphrase 2026!"


@pytest.fixture
def delivery(monkeypatch):
    messages = []
    monkeypatch.setattr(mail, "configured", lambda: True)
    monkeypatch.setattr(
        mail, "send", lambda to, subject, body: messages.append((to, subject, body))
    )
    return messages


def raw_token(messages):
    return next(line for line in messages[-1][2].splitlines() if "/#" in line).split(
        "=", 1
    )[1]


def invite(client, owner, email="native@example.test", role="member", projects=None):
    r = client.post(
        "/api/invitations",
        headers=owner,
        json={"email": email, "role": role, "project_ids": projects or []},
    )
    assert r.status_code == 201, r.text
    return r.json()["invitation_link"].split("#invite=")[1]


def submit(client, token, password=PW):
    return client.post(
        "/api/auth/password/set",
        json={"token": token, "password": password, "password_confirmation": password},
    )


def enroll(
    client, owner, delivery, email="native@example.test", role="member", projects=None
):
    token = invite(client, owner, email, role, projects)
    r = client.post(
        "/api/auth/enrollment/request", json={"invitation_token": token, "email": email}
    )
    assert r.status_code == 202, r.text
    verification = raw_token(delivery)
    result = submit(client, verification)
    assert result.status_code == 200, result.text
    login = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 200, login.text
    return {"Authorization": "Bearer " + login.json()["access_token"]}


def test_invitation_requires_mail_proof_not_just_invite_and_preserves_owner(
    client, owner, delivery
):
    project = client.post(
        "/api/records/projects", headers=owner, json={"name": "Assigned"}
    ).json()
    raw = invite(client, owner, projects=[project["id"]])
    assert submit(client, raw).status_code == 410
    assert (
        client.post(
            "/api/auth/enrollment/request",
            json={"invitation_token": raw, "email": "wrong@example.test"},
        ).status_code
        == 400
    )
    r = client.post(
        "/api/auth/enrollment/request",
        json={"invitation_token": raw, "email": "native@example.test"},
    )
    assert r.status_code == 202 and delivery[-1][0] == "native@example.test"
    verification = raw_token(delivery)
    with SessionLocal() as db:
        token = db.scalar(select(EmailToken))
        assert (
            token.token_hash == members.digest(verification)
            and verification not in token.token_hash
        )
        assert (
            db.scalar(select(User).where(User.email == "native@example.test")) is None
        )
        assert db.scalar(select(Invitation)).accepted_by is None
    assert (
        client.post("/api/auth/password/check", json={"token": verification}).json()[
            "purpose"
        ]
        == "enrollment"
    )
    assert (
        client.post(
            "/api/auth/password/set",
            json={
                "token": verification,
                "password": PW,
                "password_confirmation": PW + "x",
            },
        ).status_code
        == 422
    )
    assert submit(client, verification).status_code == 200
    assert submit(client, verification).status_code == 410
    assert (
        client.post(
            "/api/auth/enrollment/request",
            json={"invitation_token": raw, "email": "native@example.test"},
        ).status_code
        == 410
    )
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "native@example.test"))
        assert (
            user.email_verified
            and user.local_password_enabled
            and user.password_hash != PW
        )
        assert (
            db.scalar(select(OAuthIdentity).where(OAuthIdentity.user_id == user.id))
            is None
        )
    login = client.post(
        "/api/auth/login", json={"email": "native@example.test", "password": PW}
    )
    h = {"Authorization": "Bearer " + login.json()["access_token"]}
    assert client.get("/api/auth/me", headers=h).json()["role"] == "member"
    assert [p["id"] for p in client.get("/api/records/projects", headers=h).json()] == [
        project["id"]
    ]
    assert client.get("/api/members", headers=h).status_code == 403
    assert client.get("/api/auth/me", headers=owner).status_code == 200
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "owner@example.com", "password": "test-owner-password"},
        ).status_code
        == 200
    )


def test_forgot_neutral_email_failure_diagnostics_and_missing_delivery(
    client, owner, delivery, monkeypatch, caplog
):
    unknown = client.post(
        "/api/auth/password/forgot", json={"email": "unknown@example.test"}
    )
    known = client.post(
        "/api/auth/password/forgot", json={"email": "owner@example.com"}
    )
    assert (
        unknown.status_code == known.status_code == 202
        and unknown.json() == known.json()
    )
    assert len(delivery) == 1
    token = raw_token(delivery)
    assert token not in caplog.text and "test-owner-password" not in caplog.text

    def fail(*args):
        raise smtplib.SMTPAuthenticationError(
            535, b"private-provider-response-with-secret"
        )

    monkeypatch.setattr(mail, "send", fail)
    response = client.post(
        "/api/auth/password/forgot", json={"email": "owner@example.com"}
    )
    assert response.json() == known.json()
    status = client.get("/api/workspace/email-status", headers=owner).json()
    assert status["failure_code"] == "authentication_failed"
    assert "private-provider" not in str(status) + caplog.text
    assert client.get("/api/workspace/email-status").status_code == 401
    monkeypatch.setattr(mail, "configured", lambda: False)
    a = client.post("/api/auth/password/forgot", json={"email": "owner@example.com"})
    b = client.post("/api/auth/password/forgot", json={"email": "unknown@example.test"})
    assert a.json() == b.json() and not a.json()["delivery_available"]
    assert "No recovery email was sent" in a.json()["message"]
    invitation = invite(client, owner)
    assert (
        client.post(
            "/api/auth/enrollment/request",
            json={"email": "native@example.test", "invitation_token": invitation},
        ).status_code
        == 503
    )


def test_reset_revokes_sessions_all_links_and_keeps_roles_identity_grants(
    client, owner, delivery
):
    # A legacy OAuth-only account establishes a local password only through mail proof.
    invitation = invite(client, owner, "oauth-only@example.test", "viewer")
    claims = {
        "iss": "https://issuer.example/",
        "sub": "auth0|existing",
        "email": "oauth-only@example.test",
        "email_verified": True,
    }
    with SessionLocal.begin() as db:
        user, principal = members.accept(db, claims, members.digest(invitation))
        previous = issue_token(user, db)
        uid = user.id
        original_identity = db.scalar(
            select(OAuthIdentity).where(OAuthIdentity.user_id == uid)
        ).id
    assert (
        client.post(
            "/api/auth/login", json={"email": "oauth-only@example.test", "password": PW}
        ).status_code
        == 401
    )
    for _ in range(2):
        assert (
            client.post(
                "/api/auth/password/forgot", json={"email": "oauth-only@example.test"}
            ).status_code
            == 202
        )
    first = raw_token(delivery[:-1])
    second = raw_token(delivery)
    assert submit(client, first).status_code == 200
    assert submit(client, second).status_code == 410
    assert (
        client.get(
            "/api/auth/me", headers={"Authorization": "Bearer " + previous}
        ).status_code
        == 401
    )
    new = client.post(
        "/api/auth/login", json={"email": "oauth-only@example.test", "password": PW}
    )
    assert new.status_code == 200
    with SessionLocal() as db:
        assert db.get(OAuthIdentity, original_identity).user_id == uid
        assert (
            db.scalar(select(Membership).where(Membership.user_id == uid)).role
            == "viewer"
        )
        assert db.scalar(
            select(Audit).where(
                Audit.action == "account.password_reset", Audit.record_id == uid
            )
        )
    headers = {"Authorization": "Bearer " + new.json()["access_token"]}
    assert (
        client.post(
            "/api/records/projects", headers=headers, json={"name": "Forbidden"}
        ).status_code
        == 403
    )
    assert client.get("/api/workspace/email-status", headers=headers).status_code == 403


def test_expired_tokens_cancelled_invites_suspension_and_removal(
    client, owner, delivery
):
    invitation = invite(client, owner)
    client.post(
        "/api/auth/enrollment/request",
        json={"email": "native@example.test", "invitation_token": invitation},
    )
    verification = raw_token(delivery)
    with SessionLocal.begin() as db:
        db.scalar(select(Invitation)).cancelled_at = __import__(
            "app.models", fromlist=["now"]
        ).now()
    assert submit(client, verification).status_code == 410
    for status in ("suspended", "removed"):
        email = status + "@example.test"
        h = enroll(client, owner, delivery, email)
        client.post("/api/auth/password/forgot", json={"email": email})
        reset = raw_token(delivery)
        member = next(
            m
            for m in client.get("/api/members", headers=owner).json()
            if m["email"] == email
        )
        assert (
            client.put(
                "/api/members/" + member["id"],
                headers=owner,
                json={
                    "role": "member",
                    "status": status,
                    "project_ids": [],
                    "expected_version": member["version"],
                },
            ).status_code
            == 200
        )
        assert submit(client, reset).status_code == 410
        before = len(delivery)
        client.post("/api/auth/password/forgot", json={"email": email})
        assert len(delivery) == before
        assert client.get("/api/auth/me", headers=h).status_code in (401, 403)
        assert (
            client.post(
                "/api/auth/login", json={"email": email, "password": PW}
            ).status_code
            == 401
        )
        with SessionLocal() as db:
            assert db.get(Membership, member["id"]).status == status
    # Use a fresh request identity budget rather than weakening throttles.
    with SessionLocal.begin() as db:
        from app.models import LoginBucket

        db.query(LoginBucket).delete()
    client.post("/api/auth/password/forgot", json={"email": "owner@example.com"})
    expired = raw_token(delivery)
    with SessionLocal.begin() as db:
        db.scalar(
            select(EmailToken).where(EmailToken.token_hash == members.digest(expired))
        ).expires_at = int(time()) - 1
    assert (
        client.post("/api/auth/password/check", json={"token": expired}).status_code
        == 410
    )
    assert submit(client, expired).status_code == 410


def test_concurrent_reset_single_winner_and_throttling(client, owner, delivery):
    client.post("/api/auth/password/forgot", json={"email": "owner@example.com"})
    token = raw_token(delivery)
    gate = Barrier(2)

    def redeem(_):
        gate.wait()
        return submit(client, token).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(redeem, range(2)))
    assert sorted(results) == [200, 410]
    for _ in range(3):
        response = client.post(
            "/api/auth/password/forgot", json={"email": "missing@example.test"}
        )
    assert (
        client.post(
            "/api/auth/password/forgot", json={"email": "missing@example.test"}
        ).status_code
        == 429
    )
    junk = "x" * 43
    for _ in range(10):
        assert (
            client.post("/api/auth/password/check", json={"token": junk}).status_code
            == 410
        )
    assert (
        client.post("/api/auth/password/check", json={"token": junk}).status_code == 429
    )
    for _ in range(3):
        assert (
            client.post(
                "/api/auth/login", json={"email": "owner@example.com", "password": PW}
            ).status_code
            == 200
        )


def test_links_use_trusted_origin_and_web_oauth_disabled(client, owner, delivery):
    client.post(
        "/api/auth/password/forgot",
        headers={"Host": "localhost"},
        json={"email": "owner@example.com"},
    )
    assert settings().public_app_url + "/#reset=" in delivery[-1][2]
    assert "testserver/#" not in delivery[-1][2]
    assert client.get("/api/auth/oauth/config").json() == {
        "ready": False,
        "retired": True,
    }
    assert client.get("/api/auth/oauth/start").status_code == 410
    assert (
        client.get(
            "/api/auth/oauth/callback", params={"code": "old", "state": "old"}
        ).status_code
        == 410
    )
    assert client.post("/api/auth/oauth/session").status_code == 410


def test_smtp_adapter_requires_tls_and_never_uses_untrusted_sender(monkeypatch):
    calls = []
    s = settings()
    for key, value in {
        "mail_provider": "smtp",
        "mail_from": "aq@example.test",
        "smtp_host": "smtp.example.test",
        "smtp_port": 587,
        "smtp_security": "starttls",
        "smtp_username": "synthetic-user",
    }.items():
        monkeypatch.setattr(s, key, value)
    from pydantic import SecretStr

    monkeypatch.setattr(s, "smtp_password", SecretStr("synthetic-mail-credential"))

    class SMTP:
        def __init__(self, **kwargs):
            calls.append(("connect", kwargs))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def ehlo(self):
            calls.append(("ehlo",))

        def starttls(self, context):
            calls.append(("tls", context.verify_mode, context.check_hostname))

        def login(self, *args):
            calls.append(("auth",))

        def send_message(self, message):
            calls.append(("send", message["From"], message["To"]))
            return {}

    monkeypatch.setattr(mail.smtplib, "SMTP", SMTP)
    assert mail.configured()
    mail.send(
        "authorized@example.test",
        "Synthetic test",
        "Synthetic body without a capability",
    )
    assert next(i for i, x in enumerate(calls) if x[0] == "tls") < next(
        i for i, x in enumerate(calls) if x[0] == "auth"
    )
    import ssl

    assert ("tls", ssl.CERT_REQUIRED, True) in calls
    assert ("send", "aq@example.test", "authorized@example.test") in calls

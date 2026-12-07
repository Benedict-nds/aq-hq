"""Owner-only identity review context and explicit linking; synthetic identities only."""

from sqlalchemy import select
from app.db import SessionLocal
from app.models import User, Membership, OAuthIdentity, Audit
from test_team import join

ISSUER = "https://synthetic-issuer.example/"


def test_owner_context_uses_authenticated_user_and_has_no_side_effects(
    client, owner, agent, monkeypatch
):
    monkeypatch.setenv("MCP_OAUTH_ISSUER", ISSUER)
    account = join(client, owner, "member@example.test", [])
    viewer = join(client, owner, "viewer@example.test", [], "viewer")
    for headers in (account["headers"], viewer["headers"], agent):
        assert (
            client.get(
                "/api/members/identity-link-context", headers=headers
            ).status_code
            == 403
        )
    assert client.get("/api/members/identity-link-context").status_code == 401
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
        initial_count = len(list(db.scalars(select(OAuthIdentity))))
    response = client.get("/api/members/identity-link-context", headers=owner)
    assert response.status_code == 200
    context = response.json()
    assert context == {
        "user_id": uid,
        "role": "owner",
        "workspace_id": "workspace",
        "issuer": ISSUER,
        "identities": [],
    }
    with SessionLocal() as db:
        assert len(list(db.scalars(select(OAuthIdentity)))) == initial_count
        assert db.scalar(select(Audit).where(Audit.action == "identity.linked")) is None


def test_explicit_link_enforces_owner_exact_issuer_conflicts_and_audit(
    client, owner, agent, monkeypatch
):
    monkeypatch.setenv("MCP_OAUTH_ISSUER", ISSUER)
    member = join(client, owner, "member@example.test", [])
    context = client.get("/api/members/identity-link-context", headers=owner).json()
    payload = {
        "user_id": context["user_id"],
        "issuer": ISSUER,
        "subject": "google-oauth2|synthetic-owner",
    }
    with SessionLocal() as db:
        before = [
            (m.id, m.role, m.status, m.agent_epoch)
            for m in db.scalars(select(Membership))
        ]
        old_hash = db.get(User, context["user_id"]).password_hash
    for headers in (member["headers"], agent):
        assert (
            client.post(
                "/api/members/identity-link", headers=headers, json=payload
            ).status_code
            == 403
        )
    assert (
        client.post(
            "/api/members/identity-link",
            headers=owner,
            json={**payload, "issuer": ISSUER.rstrip("/")},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/members/identity-link",
            headers=owner,
            json={**payload, "subject": " "},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/members/identity-link",
            headers=owner,
            json={**payload, "subject": member["subject"]},
        ).status_code
        == 409
    )
    result = client.post("/api/members/identity-link", headers=owner, json=payload)
    assert result.status_code == 200, result.text
    context = client.get("/api/members/identity-link-context", headers=owner).json()
    assert (
        context["identities"][0]["issuer"] == ISSUER
        and context["identities"][0]["subject"] == payload["subject"]
    )
    with SessionLocal() as db:
        assert [
            (m.id, m.role, m.status, m.agent_epoch)
            for m in db.scalars(select(Membership))
        ] == before
        assert db.get(User, payload["user_id"]).password_hash == old_hash
        audit = db.scalar(select(Audit).where(Audit.action == "identity.linked"))
        assert (
            audit.detail["user_id"] == payload["user_id"]
            and audit.detail["subject"] == payload["subject"]
        )

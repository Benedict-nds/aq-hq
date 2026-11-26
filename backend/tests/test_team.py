"""Synthetic users have different project grants; no production identities or secrets."""

from time import time
from secrets import token_urlsafe
from types import SimpleNamespace
import jwt
import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from app import members, access
from app.db import SessionLocal
from app.models import (
    User,
    Membership,
    OAuthIdentity,
    Invitation,
    Audit,
    Comment,
    ProjectAccess,
    IntegrationEvidence,
)
from app.security import issue_token, agent_token
from app.mcp.http import HttpSettings, create_app
from app.mcp import server
from app.integration import binding_id, observe

ISSUER = "https://synthetic-issuer.example/"


def create_project(c, owner, name):
    response = c.post("/api/records/projects", headers=owner, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def join(c, owner, email, project_ids, role="member", subject=None):
    r = c.post(
        "/api/invitations",
        headers=owner,
        json={"email": email, "role": role, "project_ids": project_ids},
    )
    assert r.status_code == 201, r.text
    invitation = r.json()
    raw = invitation["invitation_link"].split("#invite=")[1]
    claims = {
        "iss": ISSUER,
        "sub": subject or "auth0|" + email,
        "email": email,
        "email_verified": True,
    }
    with SessionLocal.begin() as db:
        user, principal = members.accept(db, claims, members.digest(raw))
        token = issue_token(user, db)
        uid = user.id
        identity = db.scalar(select(OAuthIdentity).where(OAuthIdentity.user_id == uid))
        member = access.membership(db, principal)
        mid, iid, epoch = member.id, identity.id, member.agent_epoch
    return {
        "uid": uid,
        "mid": mid,
        "iid": iid,
        "epoch": epoch,
        "subject": claims["sub"],
        "headers": {"Authorization": "Bearer " + token},
        "agent": {"Authorization": "Bearer " + agent_token(uid, iid, epoch)},
        "invitation": invitation,
        "raw": raw,
    }


@pytest.fixture
def shared(client, owner):
    a = create_project(client, owner, "Project A")
    b = create_project(client, owner, "Project B")
    task = client.post(
        "/api/records/tasks",
        headers=owner,
        json={"title": "Task A", "project_id": a["id"]},
    ).json()
    other_task = client.post(
        "/api/records/tasks",
        headers=owner,
        json={"title": "Task B", "project_id": b["id"]},
    ).json()
    first = join(client, owner, "first@example.test", [a["id"]])
    second = join(client, owner, "second@example.test", [b["id"]])
    viewer = join(client, owner, "viewer@example.test", [a["id"]], "viewer")
    return a, b, task, other_task, first, second, viewer


def test_invitation_expiry_reuse_cancel_identity_and_hash(client, owner):
    project = create_project(client, owner, "Invites")
    r = client.post(
        "/api/invitations",
        headers=owner,
        json={"email": "invited@example.test", "project_ids": [project["id"]]},
    )
    result = r.json()
    raw = result["invitation_link"].split("#invite=")[1]
    with SessionLocal.begin() as db:
        invitation = db.get(Invitation, result["id"])
        assert (
            invitation.token_hash == members.digest(raw)
            and invitation.token_hash != raw
        )
        claims = {
            "iss": ISSUER,
            "sub": "auth0|wrong",
            "email": "wrong@example.test",
            "email_verified": True,
        }
        with pytest.raises(HTTPException, match="403"):
            members.accept(db, claims, members.digest(raw))
        claims.update(
            email="invited@example.test", sub="auth0|invited", email_verified=False
        )
        with pytest.raises(HTTPException, match="403"):
            members.accept(db, claims, members.digest(raw))
        assert invitation.accepted_by is None
    claims["email_verified"] = True
    with SessionLocal.begin() as db:
        members.accept(db, claims, members.digest(raw))
    with SessionLocal.begin() as db:
        with pytest.raises(HTTPException, match="410"):
            members.accept(db, claims, members.digest(raw))
    for mode in ("expired", "cancelled"):
        r = client.post(
            "/api/invitations", headers=owner, json={"email": mode + "@example.test"}
        ).json()
        token = r["invitation_link"].split("#invite=")[1]
        if mode == "cancelled":
            assert (
                client.post(
                    "/api/invitations/" + r["id"] + "/cancel", headers=owner
                ).status_code
                == 200
            )
        else:
            with SessionLocal.begin() as db:
                db.get(Invitation, r["id"]).expires_at = int(time()) - 1
        with SessionLocal.begin() as db:
            with pytest.raises(HTTPException, match="410"):
                members.accept(
                    db,
                    {**claims, "email": mode + "@example.test"},
                    members.digest(token),
                )
    with SessionLocal.begin() as db:
        with pytest.raises(HTTPException, match="403"):
            members.accept(
                db,
                {
                    "iss": ISSUER,
                    "sub": "unknown",
                    "email": "stranger@example.test",
                    "email_verified": True,
                },
            )
        assert not db.scalar(select(User).where(User.email == "stranger@example.test"))


def test_role_and_project_relationship_isolation(client, owner, shared):
    a, b, task, other, first, second, viewer = shared
    for user, allowed, denied in ((first, a, b), (second, b, a), (viewer, a, b)):
        assert [
            p["id"]
            for p in client.get("/api/records/projects", headers=user["headers"]).json()
        ] == [allowed["id"]]
        assert (
            client.get(
                "/api/records/projects/" + denied["id"], headers=user["headers"]
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/records/projects/" + denied["id"] + "/comments",
                headers=user["headers"],
            ).status_code
            == 404
        )
        assert client.get("/api/audit", headers=user["headers"]).status_code == 403
        assert client.get("/api/workload", headers=user["headers"]).status_code == 403
        assert client.get("/api/members", headers=user["headers"]).status_code == 403
        assert (
            client.post(
                "/api/invitations",
                headers=user["headers"],
                json={"email": "no@example.test"},
            ).status_code
            == 403
        )
    assert (
        client.get(
            "/api/records/tasks/" + other["id"], headers=first["headers"]
        ).status_code
        == 404
    )
    for kind, payload in [
        ("scopes", {"title": "Scope", "project_id": b["id"]}),
        ("milestones", {"title": "Milestone", "project_id": b["id"]}),
        ("costing", {"title": "Costs", "project_id": a["id"]}),
    ]:
        row = client.post("/api/records/" + kind, headers=owner, json=payload).json()
        assert (
            client.get(
                f"/api/records/{kind}/{row['id']}", headers=first["headers"]
            ).status_code
            == 404
        )
    path = "/api/records/tasks/" + task["id"]
    changed = {**task["data"], "status": "in_progress"}
    assert (
        client.put(
            path,
            headers=viewer["headers"],
            json={"expected_version": 1, "data": changed},
        ).status_code
        == 403
    )
    assert (
        client.put(
            path,
            headers=first["headers"],
            json={"expected_version": 1, "data": {**changed, "project_id": b["id"]}},
        ).status_code
        == 403
    )
    assert (
        client.put(
            path,
            headers=first["headers"],
            json={"expected_version": 1, "data": {**changed, "title": "Not permitted"}},
        ).status_code
        == 403
    )
    updated = client.put(
        path, headers=first["headers"], json={"expected_version": 1, "data": changed}
    )
    assert updated.status_code == 200 and updated.json()["version"] == 2
    assert (
        client.post(
            "/api/records/tasks",
            headers=first["headers"],
            json={"title": "Not permitted", "project_id": a["id"]},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/records/projects/" + a["id"] + "/comments",
            headers=viewer["headers"],
            json={"content": "Cannot write"},
        ).status_code
        == 403
    )


def test_last_owner_lifecycle_capacity_and_no_email_linking(client, owner, shared):
    a, b, task, other, first, second, viewer = shared
    rows = client.get("/api/members", headers=owner).json()
    original = next(m for m in rows if m["role"] == "owner")
    for role, status in [
        ("member", "active"),
        ("owner", "removed"),
        ("owner", "suspended"),
    ]:
        assert (
            client.put(
                "/api/members/" + original["id"],
                headers=owner,
                json={
                    "role": role,
                    "status": status,
                    "project_ids": [],
                    "expected_version": original["version"],
                },
            ).status_code
            == 409
        )
    capacity = client.post(
        "/api/records/team",
        headers=owner,
        json={"name": "First member", "role": "Engineer"},
    ).json()
    assert (
        client.put(
            "/api/capacity-links/" + capacity["id"],
            headers=owner,
            json={"user_id": first["uid"]},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/records/projects/" + b["id"], headers=first["headers"]
        ).status_code
        == 404
    )
    claims = {
        "iss": ISSUER,
        "sub": "auth0|unlinked-same-email",
        "email": "first@example.test",
        "email_verified": True,
    }
    with SessionLocal.begin() as db:
        with pytest.raises(HTTPException, match="403"):
            members.accept(db, claims)
    for status in ("suspended", "removed"):
        row = next(
            m
            for m in client.get("/api/members", headers=owner).json()
            if m["id"] == first["mid"]
        )
        assert (
            client.put(
                "/api/members/" + first["mid"],
                headers=owner,
                json={
                    "role": "member",
                    "status": status,
                    "project_ids": [a["id"]],
                    "expected_version": row["version"],
                },
            ).status_code
            == 200
        )
        assert client.get(
            "/api/records/projects", headers=first["headers"]
        ).status_code in (401, 403)
        assert (
            client.get("/api/records/projects", headers=first["agent"]).status_code
            == 403
        )


def test_proposal_identity_atomicity_revocation_and_retry(client, owner, shared):
    a, b, task, other, first, second, viewer = shared

    def submit(user, ops, key="same-key"):
        return client.post(
            "/api/proposals",
            headers=user["agent"],
            json={
                "request_key": key,
                "explanation": "Synthetic scoped change for owner review.",
                "operations": ops,
            },
        )

    def operation(row, description):
        return {
            "kind": "tasks",
            "action": "update",
            "record_id": row["id"],
            "expected_version": row["version"],
            "data": {**row["data"], "description": description},
        }

    p = submit(first, [operation(task, "First change")]).json()
    q = submit(second, [operation(other, "Second change")]).json()
    assert (
        p["id"] != q["id"]
        and p["initiating_user_id"] == first["uid"]
        and p["agent_identity"] == first["iid"]
    )
    assert submit(first, [operation(task, "First change")]).json()["id"] == p["id"]
    assert [
        x["id"] for x in client.get("/api/proposals", headers=second["headers"]).json()
    ] == [q["id"]]
    assert submit(first, [operation(other, "Forbidden")], "cross").status_code == 404
    assert submit(viewer, [operation(task, "Forbidden")], "viewer").status_code == 403
    assert (
        client.post(
            "/api/proposals/" + p["id"] + "/approved", headers=first["agent"]
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/proposals/" + p["id"] + "/approved", headers=first["headers"]
        ).status_code
        == 403
    )
    comment_op = {
        "kind": "comments",
        "action": "create",
        "data": {
            "record_kind": "projects",
            "record_id": a["id"],
            "content": "Must roll back",
        },
    }
    atomic = submit(
        first, [comment_op, operation(task, "Stale operation")], "atomic"
    ).json()
    assert (
        client.post(
            "/api/proposals/" + p["id"] + "/approved", headers=owner
        ).status_code
        == 200
    )
    assert (
        client.post("/api/proposals/" + p["id"] + "/approved", headers=owner).json()[
            "result"
        ][0]["version"]
        == 2
    )
    assert (
        client.post(
            "/api/proposals/" + atomic["id"] + "/approved", headers=owner
        ).status_code
        == 409
    )
    with SessionLocal() as db:
        assert not db.scalar(select(Comment).where(Comment.content == "Must roll back"))
        entry = db.scalar(
            select(Audit).where(
                Audit.record_id == task["id"], Audit.action == "tasks.update"
            )
        )
        assert (
            entry.detail["initiating_user_id"] == first["uid"]
            and entry.detail["agent_identity"] == first["iid"]
        )
    row = next(
        m
        for m in client.get("/api/members", headers=owner).json()
        if m["id"] == second["mid"]
    )
    client.put(
        "/api/members/" + second["mid"],
        headers=owner,
        json={
            "role": "member",
            "status": "active",
            "project_ids": [],
            "expected_version": row["version"],
        },
    )
    assert (
        client.post(
            "/api/proposals/" + q["id"] + "/approved", headers=owner
        ).status_code
        == 404
    )
    assert client.get("/api/proposals", headers=second["headers"]).json() == []


def test_comments_mentions_notifications_and_ownership(client, owner, shared):
    a, b, task, other, first, second, viewer = shared
    base = "/api/records/projects/" + a["id"] + "/comments"
    candidates = client.get(
        "/api/records/projects/" + a["id"] + "/mention-candidates",
        headers=first["headers"],
    ).json()
    assert first["uid"] in {m["id"] for m in candidates} and second["uid"] not in {
        m["id"] for m in candidates
    }
    assert viewer["uid"] in {m["id"] for m in candidates}
    assert (
        client.post(
            base,
            headers=first["headers"],
            json={"content": "@second@example.test", "mentions": [second["uid"]]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            base,
            headers=first["headers"],
            json={"content": "No mention token", "mentions": [viewer["uid"]]},
        ).status_code
        == 422
    )
    root = client.post(
        base,
        headers=first["headers"],
        json={
            "content": "Please review @viewer@example.test",
            "mentions": [viewer["uid"]],
        },
    ).json()
    assert root["author"] == "first@example.test"
    notes = client.get("/api/notifications", headers=viewer["headers"]).json()
    assert len(notes) == 1 and not notes[0]["read"]
    assert (
        client.post(
            "/api/notifications/" + notes[0]["id"] + "/read", headers=first["headers"]
        ).status_code
        == 404
    )
    assert client.get("/api/notifications", headers=second["headers"]).json() == []
    assert (
        client.post(
            "/api/notifications/" + notes[0]["id"] + "/read", headers=viewer["headers"]
        ).status_code
        == 200
    )
    reply = client.post(
        base, headers=owner, json={"content": "Owner reply", "parent_id": root["id"]}
    ).json()
    assert (
        client.put(
            base + "/" + root["id"],
            headers=owner,
            json={"content": "Cannot rewrite member", "expected_version": 1},
        ).status_code
        == 403
    )
    assert (
        client.request(
            "DELETE",
            base + "/" + root["id"],
            headers=first["headers"],
            json={"expected_version": 1},
        ).status_code
        == 200
    )
    assert (
        client.get(base, headers=first["headers"]).json()["items"][0]["replies"][
            "items"
        ][0]["id"]
        == reply["id"]
    )
    assert client.get("/api/notifications", headers=viewer["headers"]).json() == []
    p = client.post(
        "/api/proposals",
        headers=first["agent"],
        json={
            "request_key": "agent-comment",
            "explanation": "A clearly attributed agent comment.",
            "operations": [
                {
                    "kind": "comments",
                    "action": "create",
                    "data": {
                        "record_kind": "projects",
                        "record_id": a["id"],
                        "content": "Proposed by a personal agent",
                    },
                }
            ],
        },
    ).json()
    result = client.post(
        "/api/proposals/" + p["id"] + "/approved", headers=owner
    ).json()["result"][0]
    assert (
        result["author"] == "AQ Agent"
        and result["initiating_member"] == "first@example.test"
    )
    forged = {
        "kind": "comments",
        "action": "update",
        "record_id": result["id"],
        "expected_version": 1,
        "data": {
            "record_kind": "projects",
            "record_id": a["id"],
            "content": "Other agent",
        },
    }
    # Grant second access temporarily: authorship still prevents impersonation.
    with SessionLocal.begin() as db:
        db.add(ProjectAccess(membership_id=second["mid"], project_id=a["id"]))
    assert (
        client.post(
            "/api/proposals",
            headers=second["agent"],
            json={
                "request_key": "forged",
                "explanation": "Must not impersonate another member agent.",
                "operations": [forged],
            },
        ).status_code
        == 403
    )


def test_personal_connection_evidence_disable_and_revoke(
    client, owner, shared, monkeypatch
):
    a, b, task, other, first, second, viewer = shared
    config = HttpSettings(
        _env_file=None,
        auth_mode="oauth",
        resource_url="https://aq.example/mcp",
        oauth_issuer=ISSUER,
        oauth_jwks_url=ISSUER + "jwks",
        oauth_client_id="shared-client",
    )
    monkeypatch.setattr("app.mcp.http.HttpSettings", lambda: config)
    observe(binding_id(config, first["uid"], first["iid"]))
    one = client.get("/api/workspace/settings", headers=first["headers"]).json()
    two = client.get("/api/workspace/settings", headers=second["headers"]).json()
    assert (
        one["integration"]["status"] == "activity_observed"
        and two["integration"]["status"] == "configured"
    )
    assert one["integration"]["endpoint"] == "https://aq.example/mcp"
    assert one["workspace"]["role"] == "member" and second["uid"] not in str(one)
    assert (
        client.post(
            "/api/integration/agent-access",
            headers=first["headers"],
            json={"enabled": False},
        ).status_code
        == 200
    )
    assert (
        client.get("/api/records/projects", headers=first["agent"]).status_code == 403
    )
    assert (
        client.get("/api/workspace/settings", headers=first["headers"]).json()[
            "integration"
        ]["status"]
        == "disabled"
    )
    assert (
        client.get("/api/records/projects", headers=first["headers"]).status_code == 200
    )
    assert (
        client.get("/api/records/projects", headers=second["agent"]).status_code == 200
    )
    assert (
        client.post(
            "/api/integration/agent-access",
            headers=first["agent"],
            json={"enabled": True},
        ).status_code
        == 403
    )
    assert (
        client.post("/api/integration/revoke", headers=first["headers"]).status_code
        == 200
    )
    with SessionLocal() as db:
        assert not db.get(OAuthIdentity, first["iid"]).enabled


def test_shared_mcp_tokens_project_isolation_and_next_request_suspension(
    client, owner, shared, monkeypatch
):
    a, b, task, other, first, second, viewer = shared
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "fetch_data",
        lambda self: {"keys": [{**jwk, "kid": "synthetic"}]},
    )
    config = HttpSettings(
        _env_file=None,
        auth_mode="oauth",
        resource_url="https://aq.example/mcp",
        oauth_issuer=ISSUER,
        oauth_jwks_url=ISSUER + "jwks",
        oauth_client_id="shared-client",
    )

    monkeypatch.setattr("app.mcp.http.HttpSettings", lambda: config)

    def rest_client(**kwargs):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(
                app=__import__("app.main", fromlist=["app"]).app
            ),
            **kwargs,
        )

    monkeypatch.setattr(server, "httpx", SimpleNamespace(AsyncClient=rest_client))

    def headers(user, **overrides):
        token = jwt.encode(
            {
                "iss": ISSUER,
                "sub": user["subject"],
                "aud": config.resource_url,
                "azp": config.oauth_client_id,
                "scope": "aq:agent",
                "exp": int(time()) + 300,
                **overrides,
            },
            private,
            algorithm="RS256",
            headers={"kid": "synthetic"},
        )
        return {
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
        }

    def rpc(c, h, name, args):
        return c.post(
            "/mcp",
            headers=h,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            },
        )

    import json

    with TestClient(create_app(config), base_url="https://aq.example") as mcp:
        auth = headers(
            first, aq_user_id=second["uid"]
        )  # Untrusted injected claim must be overwritten.
        r = rpc(mcp, auth, "list_records", {"kind": "projects"}).json()["result"]
        assert not r.get("isError")
        assert a["id"] in str(r) and b["id"] not in str(r)
        r = rpc(
            mcp, auth, "get_record", {"kind": "tasks", "record_id": other["id"]}
        ).json()["result"]
        assert r["isError"]
        r = rpc(mcp, headers(second), "list_records", {"kind": "projects"}).json()[
            "result"
        ]
        assert b["id"] in str(r) and a["id"] not in str(r)
        rpc(mcp, auth, "get_record", {"kind": "tasks", "record_id": task["id"]})
        # One endpoint, two tokens, neither can approve or administer membership.
        r = rpc(
            mcp,
            auth,
            "propose_changes",
            {
                "proposal": {
                    "request_key": "personal-mcp",
                    "explanation": "Personal MCP task proposal verification.",
                    "operations": [
                        {
                            "kind": "tasks",
                            "action": "update",
                            "record_id": task["id"],
                            "expected_version": 1,
                            "data": {
                                **task["data"],
                                "description": "MCP member result",
                            },
                        }
                    ],
                }
            },
        ).json()["result"]
        assert not r.get("isError"), r
        proposal = json.loads(r["content"][0]["text"])
        assert proposal["initiating_user_id"] == first["uid"]
        assert (
            client.post(
                "/api/proposals/" + proposal["id"] + "/approved", headers=first["agent"]
            ).status_code
            == 403
        )
        client.post("/api/proposals/" + proposal["id"] + "/approved", headers=owner)
        result = rpc(
            mcp, auth, "get_record", {"kind": "tasks", "record_id": task["id"]}
        ).json()["result"]
        assert "MCP member result" in str(result) and '"version": 2' in str(result)
        first_evidence = client.get(
            "/api/workspace/settings", headers=first["headers"]
        ).json()["integration"]
        second_evidence = client.get(
            "/api/workspace/settings", headers=second["headers"]
        ).json()["integration"]
        assert first_evidence["status"] == "verified"
        assert second_evidence["last_successful_verification_at"] is None
        row = next(
            m
            for m in client.get("/api/members", headers=owner).json()
            if m["id"] == first["mid"]
        )
        client.put(
            "/api/members/" + first["mid"],
            headers=owner,
            json={
                "role": "member",
                "status": "suspended",
                "project_ids": [a["id"]],
                "expected_version": row["version"],
            },
        )
        assert rpc(mcp, auth, "list_records", {"kind": "projects"}).status_code == 401
        assert (
            rpc(mcp, headers(second), "list_records", {"kind": "projects"}).status_code
            == 200
        )
        client.post(
            "/api/integration/agent-access",
            headers=second["headers"],
            json={"enabled": False},
        )
        assert (
            rpc(mcp, headers(second), "list_records", {"kind": "projects"}).status_code
            == 401
        )
        assert (
            client.get("/api/records/projects", headers=second["headers"]).status_code
            == 200
        )


def test_concurrent_owner_demotions_cannot_remove_last_owner(client, owner):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    second = join(client, owner, "second-owner@example.test", [], role="owner")
    rows = client.get("/api/members", headers=owner).json()
    first = next(m for m in rows if m["user_id"] != second["uid"])
    other = next(m for m in rows if m["user_id"] == second["uid"])
    gate = Barrier(2)

    def demote(args):
        row, headers = args
        gate.wait()
        return client.put(
            "/api/members/" + row["id"],
            headers=headers,
            json={
                "role": "member",
                "status": "active",
                "project_ids": [],
                "expected_version": row["version"],
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(demote, [(first, owner), (other, second["headers"])]))
    assert sorted(results) == [200, 409]
    with SessionLocal() as db:
        assert (
            len(
                list(
                    db.scalars(
                        select(Membership).where(
                            Membership.role == "owner", Membership.status == "active"
                        )
                    )
                )
            )
            == 1
        )


def test_personal_evidence_combines_only_own_explicit_identities(
    client, owner, shared, monkeypatch
):
    a, b, task, other, first, second, viewer = shared
    config = HttpSettings(
        _env_file=None,
        auth_mode="oauth",
        resource_url="https://aq.example/mcp",
        oauth_issuer=ISSUER,
        oauth_jwks_url=ISSUER + "jwks",
        oauth_client_id="shared-client",
    )
    monkeypatch.setattr("app.mcp.http.HttpSettings", lambda: config)
    with SessionLocal.begin() as db:
        db.get(OAuthIdentity, first["iid"]).enabled = False
        linked = OAuthIdentity(
            issuer=ISSUER, subject="auth0|explicit-alternative", user_id=first["uid"]
        )
        db.add(linked)
        db.flush()
        identity_id = linked.id
    observe(binding_id(config, first["uid"], identity_id))
    first_state = client.get(
        "/api/workspace/settings", headers=first["headers"]
    ).json()["integration"]
    second_state = client.get(
        "/api/workspace/settings", headers=second["headers"]
    ).json()["integration"]
    assert (
        first_state["identity_ready"] and first_state["status"] == "activity_observed"
    )
    assert second_state["last_authenticated_request_at"] is None

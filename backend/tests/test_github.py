"""Synthetic identities and mocked GitHub only; never create live issues."""

import hashlib
import hmac
import json
from time import time
from urllib.parse import parse_qs, urlsplit

import pytest
from app import github_client as gh
from app import github_service as svc
from app.config import settings
from app.db import SessionLocal
from app.models import (
    GitHubCommand,
    GitHubDelivery,
    GitHubFlow,
    GitHubIdentity,
    GitHubRepository,
    GitHubTaskLink,
    Membership,
    User,
)
from cryptography.fernet import Fernet
from sqlalchemy import func, select
from test_team import join
from test_workspace import create, update


@pytest.fixture
def github(client, owner, monkeypatch):
    c = settings()
    monkeypatch.setattr(gh, "ready", lambda: True)
    monkeypatch.setattr(
        c, "github_token_key", type(c.github_token_key)(Fernet.generate_key().decode())
    )
    monkeypatch.setattr(
        c,
        "github_webhook_secret",
        type(c.github_webhook_secret)("synthetic-secret-not-production"),
    )
    p = create(client, owner, "projects", {"name": "Private"})
    t = create(client, owner, "tasks", {"title": "Task", "project_id": p["id"]})
    with SessionLocal.begin() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
        db.add(
            GitHubIdentity(
                user_id=uid,
                github_id="111",
                login="test-owner",
                token=gh.encrypt("test-token"),
                expires_at=int(time()) + 3600,
            )
        )
        r = GitHubRepository(
            project_id=p["id"],
            installation_id="5",
            repository_id="9",
            full_name="test/private",
        )
        db.add(r)
        db.flush()
        rid = r.id
    calls = []

    def remote(method, path, token, data=None, oauth=False):
        calls.append((method, path, data))
        if path == "/login/oauth/access_token":
            return {"access_token": "secret-test-token", "expires_in": 28800}
        if path == "/user":
            return {"id": 222, "login": "verified", "email": "owner@example.com"}
        if path.startswith("/user/installations/5/repositories"):
            return {"repositories": [{"id": 9}]}
        if "/assignees" in path:
            return [{"login": "test-owner", "id": 111}]
        if path == "/repos/test/private":
            return {"id": 9, "permissions": {"push": True}}
        if method == "POST" and path.endswith("/issues"):
            return {
                "number": 12,
                "title": data["title"],
                "state": "open",
                "body": data["body"],
            }
        if "/issues/12" in path:
            return {"number": 12, "title": "Existing"}
        if "/pulls?" in path or "/issues?" in path:
            return []
        if "/actions/runs?" in path:
            return {"workflow_runs": []}
        raise AssertionError((method, path))

    monkeypatch.setattr(gh, "call", remote)
    monkeypatch.setattr(gh, "installation_token", lambda *a: "test-install-token")
    payload = {
        "repository_link_id": rid,
        "task_id": t["id"],
        "expected_task_version": 1,
        "expected_repository_version": 1,
        "title": "Issue",
        "body": "<script>untrusted</script>",
        "assignees": ["test-owner"],
        "request_key": "once",
    }
    return dict(
        project=p,
        task=t,
        repo=rid,
        uid=uid,
        calls=calls,
        payload=payload,
        remote=remote,
    )


def linked(uid, gid="333"):
    with SessionLocal.begin() as db:
        db.add(
            GitHubIdentity(
                user_id=uid,
                github_id=gid,
                login="member",
                token=gh.encrypt("test"),
                expires_at=int(time()) + 3600,
            )
        )


def test_permissions(client, owner, github, monkeypatch):
    g = github
    v = join(client, owner, "viewer@example.com", [g["project"]["id"]], "viewer")
    linked(v["uid"])
    other = join(client, owner, "other@example.com", [])
    linked(other["uid"], "444")
    assert (
        client.get(
            "/api/github/projects/" + g["project"]["id"], headers=v["headers"]
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/github/issues", headers=v["headers"], json=g["payload"]
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/github/projects/" + g["project"]["id"], headers=other["headers"]
        ).status_code
        == 404
    )
    assert client.post("/api/github/issues", json=g["payload"]).status_code == 401
    with SessionLocal.begin() as db:
        db.get(Membership, v["mid"]).status = "suspended"
    assert (
        client.get(
            "/api/github/projects/" + g["project"]["id"], headers=v["headers"]
        ).status_code
        == 401
    )
    monkeypatch.setattr(
        gh,
        "call",
        lambda *a, **k: (_ for _ in ()).throw(gh.ProviderError("access_denied")),
    )
    assert (
        client.get("/api/github/projects/" + g["project"]["id"], headers=owner).json()
        == []
    )
    assert (
        client.post("/api/github/issues", headers=owner, json=g["payload"]).status_code
        == 503
    )


def test_issue_versions_assignment_idempotency(client, owner, github):
    g = github
    for changes, status in [
        ({"assignees": ["invalid"]}, 422),
        ({"expected_task_version": 9}, 409),
    ]:
        assert (
            client.post(
                "/api/github/issues", headers=owner, json={**g["payload"], **changes}
            ).status_code
            == status
        )
    p = create(client, owner, "projects", {"name": "Other"})
    t = create(client, owner, "tasks", {"title": "Other", "project_id": p["id"]})
    assert (
        client.post(
            "/api/github/issues",
            headers=owner,
            json={**g["payload"], "task_id": t["id"]},
        ).status_code
        == 422
    )
    first = client.post("/api/github/issues", headers=owner, json=g["payload"])
    assert first.status_code == 202, first.text
    cid = first.json()["id"]
    assert first.json()["state"] == "queued"
    assert not any(m == "POST" for m, p, d in g["calls"])
    assert (
        client.post("/api/github/issues", headers=owner, json=g["payload"]).json()["id"]
        == cid
    )
    assert (
        client.post(
            "/api/github/issues",
            headers=owner,
            json={**g["payload"], "title": "Changed"},
        ).status_code
        == 409
    )
    svc.process_once()
    svc.process_once()
    assert (
        client.get("/api/github/commands/" + cid, headers=owner).json()["state"]
        == "succeeded"
    )
    assert len([m for m, p, d in g["calls"] if m == "POST"]) == 1
    assert (
        client.get("/api/github/tasks/" + g["task"]["id"], headers=owner).json()[0][
            "number"
        ]
        == 12
    )
    assert (
        client.get("/api/records/tasks/" + g["task"]["id"], headers=owner).json()[
            "data"
        ]["status"]
        == "todo"
    )


def test_agent_approval_and_execution_rechecks(client, owner, agent, github):
    g = github
    assert (
        client.post("/api/github/issues", headers=agent, json=g["payload"]).status_code
        == 403
    )
    payload = {
        "request_key": "proposal",
        "explanation": "Create issue for owner review",
        "operations": [
            {"kind": "github_issue", "action": "create", "data": g["payload"]}
        ],
    }
    response = client.post("/api/proposals", headers=agent, json=payload)
    assert response.status_code == 201, response.text
    pid = response.json()["id"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GitHubCommand)) == 0
    assert (
        client.post("/api/proposals/" + pid + "/approved", headers=agent).status_code
        == 403
    )
    r = client.post("/api/proposals/" + pid + "/approved", headers=owner)
    assert r.status_code == 200, r.text
    cid = r.json()["result"][0]["id"]
    update(client, owner, g["task"], {**g["task"]["data"], "title": "Changed"})
    svc.process_once()
    assert (
        client.get("/api/github/commands/" + cid, headers=owner).json()["state"]
        == "failed"
    )
    assert not any(m == "POST" for m, p, d in g["calls"])


def test_agent_links_pending_until_owner_approves(client, owner, agent, github):
    g = github
    data = {
        "task_id": g["task"]["id"],
        "repository_link_id": g["repo"],
        "kind": "issue",
        "number": 12,
        "expected_task_version": 1,
    }
    r = client.post(
        "/api/proposals",
        headers=agent,
        json={
            "request_key": "link",
            "explanation": "Link an existing issue to this task",
            "operations": [{"kind": "github_link", "action": "create", "data": data}],
        },
    )
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GitHubTaskLink)) == 0
    assert (
        client.post(
            "/api/proposals/" + r.json()["id"] + "/approved", headers=owner
        ).status_code
        == 200
    )
    assert (
        len(client.get("/api/github/tasks/" + g["task"]["id"], headers=owner).json())
        == 1
    )


def test_uncertain_send_reconciles_without_duplicate(
    client, owner, github, monkeypatch
):
    g = github
    sent = []

    def remote(method, path, token, data=None, **kw):
        if method == "POST":
            sent.append(data)
            raise gh.ProviderError("transport_uncertain")
        if "/issues?" in path and sent:
            return [{"number": 12, "title": "Once", "body": sent[0]["body"]}]
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(gh, "call", remote)
    cid = client.post("/api/github/issues", headers=owner, json=g["payload"]).json()[
        "id"
    ]
    svc.process_once()
    with SessionLocal.begin() as db:
        r = db.get(GitHubCommand, cid)
        assert r.state == "uncertain"
        r.retry_at = 0
    svc.process_once()
    assert len(sent) == 1
    assert (
        client.get("/api/github/commands/" + cid, headers=owner).json()["state"]
        == "succeeded"
    )


def test_rate_limit_defers_delivery(client, owner, github, monkeypatch):
    g = github
    sent = []

    def remote(method, path, token, data=None, **kw):
        if method == "POST":
            sent.append(1)
            raise gh.ProviderError("rate_limited", 120)
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(gh, "call", remote)
    cid = client.post("/api/github/issues", headers=owner, json=g["payload"]).json()[
        "id"
    ]
    svc.process_once()
    svc.process_once()
    assert len(sent) == 1
    with SessionLocal() as db:
        r = db.get(GitHubCommand, cid)
        assert r.state == "queued" and r.retry_at > int(time())


def webhook(client, payload, delivery="one", valid=True):
    raw = json.dumps(payload).encode()
    signature = (
        "sha256="
        + hmac.new(
            settings().github_webhook_secret.get_secret_value().encode(),
            raw,
            hashlib.sha256,
        ).hexdigest()
    )
    return client.post(
        "/api/github/webhook",
        content=raw,
        headers={
            "x-hub-signature-256": signature if valid else "invalid",
            "x-github-delivery": delivery,
            "x-github-event": "pull_request",
        },
    )


def test_signed_deduplicated_webhooks_never_apply_old_payload(client, owner, github):
    g = github
    payload = {
        "installation": {"id": 5},
        "repository": {"id": 9},
        "pull_request": {"state": "closed"},
    }
    assert webhook(client, payload, valid=False).status_code == 401
    assert webhook(client, payload).status_code == 202
    with SessionLocal() as db:
        version = db.get(GitHubRepository, g["repo"]).dirty_version
    assert webhook(client, payload).json()["duplicate"] is True
    with SessionLocal() as db:
        r = db.get(GitHubRepository, g["repo"])
        assert r.dirty_version == version and r.cache == {}
    assert webhook(client, [], "invalid").status_code == 422
    svc.process_once()
    assert webhook(client, payload, "late").status_code == 202
    with SessionLocal() as db:
        r = db.get(GitHubRepository, g["repo"])
        assert r.cache["pulls"] == [] and r.sync_due > 0
        assert db.scalar(select(func.count()).select_from(GitHubDelivery)) == 2


def test_notifications_exact_ids_and_current_access(client, owner, github, monkeypatch):
    g = github
    m = join(client, owner, "member@example.com", [g["project"]["id"]])
    linked(m["uid"])
    o = join(client, owner, "other@example.com", [])
    linked(o["uid"], "444")
    with SessionLocal.begin() as db:
        r = db.get(GitHubRepository, g["repo"])
        for i in range(2):
            svc.notify(
                db, r, "review_requested", "Private PR", 3, "revision", {"333", "444"}
            )
    assert client.get("/api/github/notifications", headers=owner).json() == []
    notices = client.get("/api/github/notifications", headers=m["headers"]).json()
    assert len(notices) == 1
    assert client.get("/api/github/notifications", headers=o["headers"]).json() == []
    assert (
        client.post(
            "/api/github/notifications/" + notices[0]["id"] + "/read", headers=owner
        ).status_code
        == 404
    )
    monkeypatch.setattr(
        gh,
        "call",
        lambda *a, **k: (_ for _ in ()).throw(gh.ProviderError("access_denied")),
    )
    assert client.get("/api/github/notifications", headers=m["headers"]).json() == []


def test_verified_identity_requires_explicit_session_bound_confirmation(
    client, owner, github
):
    g = github
    client.delete("/api/github/identity", headers=owner)
    url = client.post("/api/github/identity/start", headers=owner).json()["url"]
    q = parse_qs(urlsplit(url).query)
    assert q["code_challenge_method"] == ["S256"]
    state = q["state"][0]
    fid = hashlib.sha256(state.encode()).hexdigest()
    r = client.get(
        "/api/github/oauth/callback",
        params={"code": "synthetic", "state": state},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    with SessionLocal() as db:
        assert db.get(
            GitHubIdentity, g["uid"]
        ) is None and "secret-test-token" not in json.dumps(
            db.get(GitHubFlow, fid).data
        )
    assert (
        client.get("/api/github/identity/pending", headers=owner).json()[0]["github_id"]
        == "222"
    )
    assert (
        client.post(
            "/api/github/identity/confirm",
            headers=owner,
            json={"flow_id": fid, "user_id": "other"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/github/identity/confirm", headers=owner, json={"flow_id": fid}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/github/identity/confirm", headers=owner, json={"flow_id": fid}
        ).status_code
        == 410
    )
    assert (
        client.get(
            "/api/github/oauth/callback", params={"code": "again", "state": state}
        ).status_code
        == 410
    )
    with SessionLocal() as db:
        assert db.get(GitHubIdentity, g["uid"]).github_id == "222"


def test_callback_rejects_revoked_native_session(client, owner, github):
    from app.models import OwnerSession

    url = client.post("/api/github/identity/start", headers=owner).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    with SessionLocal.begin() as db:
        db.query(OwnerSession).delete()
    assert (
        client.get(
            "/api/github/oauth/callback", params={"code": "synthetic", "state": state}
        ).status_code
        == 401
    )
    assert not any(p == "/login/oauth/access_token" for m, p, d in github["calls"])


def test_owner_only_repository_management_and_selected_installations(
    client, owner, github, monkeypatch
):
    g = github
    member = join(client, owner, "member@example.com", [g["project"]["id"]])
    linked(member["uid"])
    path = "/api/github/projects/" + g["project"]["id"] + "/repositories"
    data = {"installation_id": "5", "repository_id": "9"}
    assert client.post(path, headers=member["headers"], json=data).status_code == 403

    def remote(method, path, token, data=None, **kw):
        if path.startswith("/user/installations?"):
            return {
                "installations": [
                    {"id": 5, "app_id": 77, "repository_selection": "all"}
                ]
            }
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(settings(), "github_app_id", "77")
    monkeypatch.setattr(gh, "call", remote)
    assert client.post(path, headers=owner, json=data).status_code == 403

    def selected(method, path, token, data=None, **kw):
        if path.startswith("/user/installations?"):
            return {
                "installations": [
                    {"id": 5, "app_id": 77, "repository_selection": "selected"}
                ]
            }
        if path == "/repositories/9":
            return {"id": 9, "full_name": "test/private"}
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(gh, "call", selected)
    assert client.post(path, headers=owner, json=data).status_code == 201
    # Local removal remains possible after provider authorization is lost.
    monkeypatch.setattr(
        gh,
        "call",
        lambda *a, **k: (_ for _ in ()).throw(gh.ProviderError("access_denied")),
    )
    assert (
        client.delete(
            "/api/github/repositories/" + g["repo"], headers=owner
        ).status_code
        == 200
    )


def test_current_github_permissions_rechecked_before_send(
    client, owner, github, monkeypatch
):
    g = github
    cid = client.post("/api/github/issues", headers=owner, json=g["payload"]).json()[
        "id"
    ]

    def read_only(method, path, token, data=None, **kw):
        if path == "/repos/test/private":
            return {"id": 9, "permissions": {"pull": True}}
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(gh, "call", read_only)
    svc.process_once()
    assert (
        client.get("/api/github/commands/" + cid, headers=owner).json()["state"]
        == "failed"
    )
    assert not any(m == "POST" for m, p, d in g["calls"])


def test_identity_confirmation_rejects_other_session_and_conflicting_identity(
    client, owner, github
):
    from app.models import OwnerSession
    from app.security import issue_token

    g = github
    client.delete("/api/github/identity", headers=owner)
    url = client.post("/api/github/identity/start", headers=owner).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    fid = hashlib.sha256(state.encode()).hexdigest()
    assert (
        client.get(
            "/api/github/oauth/callback",
            params={"state": state, "code": "synthetic"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    with SessionLocal.begin() as db:
        alternate = issue_token(db.get(User, g["uid"]), db)
    assert (
        client.post(
            "/api/github/identity/confirm",
            headers={"Authorization": "Bearer " + alternate},
            json={"flow_id": fid},
        ).status_code
        == 410
    )
    member = join(client, owner, "other@example.com", [])
    linked(member["uid"], "222")
    assert (
        client.post(
            "/api/github/identity/confirm", headers=owner, json={"flow_id": fid}
        ).status_code
        == 409
    )
    with SessionLocal() as db:
        assert db.get(GitHubIdentity, g["uid"]) is None
        assert not db.get(GitHubFlow, fid).used


def test_canonical_sync_maps_notifications_and_review_checks(
    client, owner, github, monkeypatch
):
    g = github
    reviewer = join(client, owner, "reviewer@example.com", [g["project"]["id"]])
    linked(reviewer["uid"], "333")
    item = {
        "number": 1,
        "title": "Review this",
        "state": "open",
        "updated_at": "2026-12-07T12:00:00Z",
        "requested_reviewers": [{"id": 333, "login": "reviewer"}],
        "requested_teams": [],
        "head": {"sha": "a" * 40},
        "user": {"id": 111},
        "mergeable_state": "blocked",
    }

    def remote(method, path, token, data=None, **kw):
        if "/pulls?state=open" in path:
            return [item]
        if "/pulls?state=closed" in path:
            return []
        if path.endswith("/pulls/1"):
            return item
        if "/pulls/1/reviews" in path:
            return [
                {
                    "state": "CHANGES_REQUESTED",
                    "submitted_at": "2026-12-07T11:00:00Z",
                    "user": {"id": 333},
                }
            ]
        if "/check-runs?" in path:
            return {
                "check_runs": [
                    {"name": "CI", "status": "completed", "conclusion": "failure"}
                ]
            }
        if "/status?" in path:
            return {"state": "failure"}
        if "/actions/runs?" in path:
            return {
                "workflow_runs": [
                    {
                        "id": 1,
                        "name": "CI",
                        "status": "completed",
                        "conclusion": "failure",
                        "run_attempt": 1,
                    }
                ]
            }
        return g["remote"](method, path, token, data, **kw)

    monkeypatch.setattr(gh, "call", remote)
    for i in range(2):
        with SessionLocal.begin() as db:
            svc.sync_repo(db, db.get(GitHubRepository, g["repo"]))
    mine = client.get("/api/github/notifications", headers=owner).json()
    theirs = client.get("/api/github/notifications", headers=reviewer["headers"]).json()
    assert {n["kind"] for n in mine} == {"changes_requested", "workflow_failed"}
    assert {n["kind"] for n in theirs} == {"review_requested", "workflow_failed"}
    assert len(mine) == len(theirs) == 2
    pulls = client.get(
        "/api/github/projects/" + g["project"]["id"], headers=owner
    ).json()[0]["data"]["pulls"]
    assert (
        pulls[0]["review_status"] == "changes_requested"
        and pulls[0]["checks"][0]["conclusion"] == "failure"
    )


def test_provider_transport_errors_are_sanitized(monkeypatch):
    import httpx

    real = httpx.Client

    def failure(request):
        raise httpx.ReadTimeout(
            "secret-provider-message-must-not-surface", request=request
        )

    monkeypatch.setattr(
        gh.httpx,
        "Client",
        lambda **kw: real(transport=httpx.MockTransport(failure), **kw),
    )
    with pytest.raises(gh.ProviderError) as raised:
        gh.call("POST", "/repos/test/private/issues", "test-secret", {"title": "Test"})
    assert (
        raised.value.category == "transport_uncertain"
        and str(raised.value) == "transport_uncertain"
    )
    with pytest.raises(gh.ProviderError) as raised:
        gh.call("GET", "/user", "test-secret")
    assert raised.value.category == "transport_unavailable"


def test_remove_task_link_only_changes_association(client, owner, agent, github):
    g = github
    payload = {k: g["payload"][k] for k in ("repository_link_id", "expected_task_version")}
    payload.update(kind="issue", number=12)
    base = f'/api/github/tasks/{g["task"]["id"]}/links'
    created = client.post(base, headers=owner, json=payload)
    assert created.status_code == 201, created.text
    lid = created.json()["id"]
    url = base + f'/{lid}/remove'
    assert client.post(url, json={"expected_task_version": 1}).status_code == 401
    assert client.post(url, headers=agent, json={"expected_task_version": 1}).status_code == 403
    assert client.post(url, headers=owner, json={"expected_task_version": 99}).status_code == 409
    before = client.get(f'/api/records/tasks/{g["task"]["id"]}', headers=owner).json()
    result = client.post(url, headers=owner, json={"expected_task_version": 1})
    assert result.status_code == 200, result.text
    assert client.get(f'/api/github/tasks/{g["task"]["id"]}', headers=owner).json() == []
    assert client.get(f'/api/records/tasks/{g["task"]["id"]}', headers=owner).json() == before
    assert all(method == "GET" for method, _, _ in g["calls"])
    with SessionLocal() as db:
        from app.models import Audit
        assert db.get(GitHubRepository, g["repo"]).active
        entry = db.scalar(select(Audit).where(Audit.action == "github.task_unlinked"))
        assert entry.detail["link_id"] == lid
        assert entry.detail["number"] == 12


def test_remove_link_checks_roles_project_and_parent(client, owner, github):
    g = github
    base = f'/api/github/tasks/{g["task"]["id"]}/links'
    lid = client.post(base, headers=owner, json={"repository_link_id": g["repo"], "expected_task_version": 1, "kind": "issue", "number": 12}).json()["id"]
    url = base + f'/{lid}/remove'
    viewer = join(client, owner, "reader@example.test", [g["project"]["id"]], "viewer")
    linked(viewer["uid"])
    assert client.post(url, headers=viewer["headers"], json={"expected_task_version": 1}).status_code == 403
    outsider = join(client, owner, "outsider@example.test", [])
    linked(outsider["uid"], "444")
    assert client.post(url, headers=outsider["headers"], json={"expected_task_version": 1}).status_code == 404
    another = create(client, owner, "tasks", {"title": "Other", "project_id": g["project"]["id"]})
    assert client.post(f'/api/github/tasks/{another["id"]}/links/{lid}/remove', headers=owner, json={"expected_task_version": 1}).status_code == 404
    member = join(client, owner, "writer@example.test", [g["project"]["id"]])
    linked(member["uid"], "555")
    assert client.post(url, headers=member["headers"], json={"expected_task_version": 1}).status_code == 200

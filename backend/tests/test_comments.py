from app.db import SessionLocal
from app.models import Audit, Comment
from sqlalchemy import select


def project(c, h, name="Comment project"):
    return c.post("/api/records/projects", headers=h, json={"name": name}).json()["id"]


def propose(c, h, op, key):
    return c.post(
        "/api/proposals",
        headers=h,
        json={
            "request_key": key,
            "explanation": "Please review this proposed comment change.",
            "operations": [op],
        },
    )


def test_comments_threads_and_access(client, owner, agent):
    pid = project(client, owner)
    base = f"/api/records/projects/{pid}/comments"
    assert client.get(base).status_code == 401
    assert (
        client.post(base, headers=agent, json={"content": "direct write"}).status_code
        == 403
    )
    assert (
        client.post(
            base, headers=owner, json={"content": "forged", "author": "agent"}
        ).status_code
        == 422
    )
    for content in [" ", "x" * 4001, "bad\x00text"]:
        assert (
            client.post(base, headers=owner, json={"content": content}).status_code
            == 422
        )
    content = "<script>alert(1)</script><img src=x onerror=alert(1)>"
    root = client.post(base, headers=owner, json={"content": content}).json()
    assert root["author"] == "owner@example.com" and root["content"] == content
    reply = client.post(
        base, headers=owner, json={"content": "Retained reply", "parent_id": root["id"]}
    ).json()
    assert (
        client.post(
            base, headers=owner, json={"content": "Too deep", "parent_id": reply["id"]}
        ).status_code
        == 422
    )
    other = project(client, owner, "Other")
    assert (
        client.get(
            f"/api/records/projects/{other}/comments/{root['id']}", headers=owner
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/records/projects/{other}/comments",
            headers=owner,
            json={"content": "Cross target", "parent_id": root["id"]},
        ).status_code
        == 404
    )
    assert client.put(
        base + "/" + root["id"],
        headers=owner,
        json={"content": "Edited", "expected_version": 1},
    ).json()["edited_at"]
    assert (
        client.request(
            "DELETE",
            base + "/" + root["id"],
            headers=owner,
            json={"expected_version": 1},
        ).status_code
        == 409
    )
    deleted = client.request(
        "DELETE", base + "/" + root["id"], headers=owner, json={"expected_version": 2}
    ).json()
    assert (
        deleted["deleted_at"] and deleted["content"] == "" and deleted["version"] == 3
    )
    thread = client.get(base, headers=agent).json()["items"][0]
    assert thread["replies"]["items"][0]["content"] == "Retained reply"
    with SessionLocal() as db:
        assert db.get(Comment, root["id"]).content == ""
        assert (
            len(list(db.scalars(select(Audit).where(Audit.action.like("comment.%")))))
            == 4
        )


def test_agent_approval_ownership_versions_and_retry(client, owner, agent):
    pid = project(client, owner)
    base = f"/api/records/projects/{pid}/comments"
    human = client.post(base, headers=owner, json={"content": "Owner comment"}).json()
    target = {"record_kind": "projects", "record_id": pid}
    op = {
        "kind": "comments",
        "action": "create",
        "data": {**target, "content": "Agent note"},
    }
    p = propose(client, agent, op, "create").json()
    assert len(client.get(base, headers=agent).json()["items"]) == 1
    assert propose(client, agent, op, "create").json()["id"] == p["id"]
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=agent).status_code
        == 403
    )
    result = client.post(f"/api/proposals/{p['id']}/approved", headers=owner).json()[
        "result"
    ][0]
    assert result["author"] == "AQ Agent"
    assert (
        client.put(
            base + "/" + result["id"],
            headers=owner,
            json={"content": "Not own", "expected_version": 1},
        ).status_code
        == 403
    )
    edit = {
        "kind": "comments",
        "action": "update",
        "record_id": human["id"],
        "expected_version": 1,
        "data": {**target, "content": "Not own"},
    }
    assert propose(client, agent, edit, "forged").status_code == 403
    edit["record_id"] = result["id"]
    p = propose(client, agent, edit, "edit").json()
    assert p["comment_context"][result["id"]]["content"] == "Agent note"
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).json()[
            "result"
        ][0]["version"]
        == 2
    )
    assert propose(client, agent, edit, "stale").status_code == 409
    delete = {**edit, "action": "delete", "expected_version": 2, "data": target}
    p = propose(client, agent, delete, "delete").json()
    assert (
        client.get(base + "/" + result["id"], headers=agent).json()["deleted_at"]
        is None
    )
    for _ in range(2):
        saved = client.post(f"/api/proposals/{p['id']}/approved", headers=owner).json()[
            "result"
        ][0]
        assert saved["deleted_at"] and saved["version"] == 3


def test_task_pagination_and_atomic_rollback(client, owner, agent):
    pid = project(client, owner)
    task = client.post(
        "/api/records/tasks", headers=owner, json={"title": "Task", "project_id": pid}
    ).json()
    base = f"/api/records/tasks/{task['id']}/comments"
    roots = [
        client.post(base, headers=owner, json={"content": f"Root {i}"}).json()
        for i in range(4)
    ]
    first = client.get(base + "?limit=2", headers=owner).json()
    second = client.get(
        base + "?limit=2&cursor=" + first["next_cursor"], headers=owner
    ).json()
    assert len({c["id"] for c in first["items"] + second["items"]}) == 4
    for i in range(5):
        client.post(
            base,
            headers=owner,
            json={"content": f"Reply {i}", "parent_id": roots[0]["id"]},
        )
    thread = next(
        c
        for c in client.get(base, headers=owner).json()["items"]
        if c["id"] == roots[0]["id"]
    )
    assert thread["reply_count"] == 5 and len(thread["replies"]["items"]) == 3
    assert (
        len(
            client.get(
                base
                + "/"
                + roots[0]["id"]
                + "/replies?cursor="
                + thread["replies"]["next_cursor"],
                headers=owner,
            ).json()["items"]
        )
        == 2
    )
    payload = {
        "request_key": "atomic",
        "explanation": "All operations must roll back together.",
        "operations": [
            {
                "kind": "comments",
                "action": "create",
                "data": {
                    "record_kind": "tasks",
                    "record_id": task["id"],
                    "content": "Must roll back",
                },
            },
            {
                "kind": "projects",
                "action": "update",
                "record_id": pid,
                "expected_version": 99,
                "data": {"name": "Stale"},
            },
        ],
    }
    p = client.post("/api/proposals", headers=agent, json=payload).json()
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 409
    )
    with SessionLocal() as db:
        assert (
            db.scalar(select(Comment).where(Comment.content == "Must roll back"))
            is None
        )


def test_execution_rechecks_versions_and_authenticated_owner(client, owner, agent):
    from app.models import User
    from app.security import passwords

    pid = project(client, owner)
    base = f"/api/records/projects/{pid}/comments"
    with SessionLocal.begin() as db:
        db.add(
            User(
                email="outsider@example.com",
                password_hash=passwords.hash("test-outsider-password"),
            )
        )
    assert (
        client.post(
            "/api/auth/login",
            json={
                "email": "outsider@example.com",
                "password": "test-outsider-password",
            },
        ).status_code
        == 401
    )
    target = {"record_kind": "projects", "record_id": pid}
    p = propose(
        client,
        agent,
        {
            "kind": "comments",
            "action": "create",
            "data": {**target, "content": "Agent original"},
        },
        "seed",
    ).json()
    c = client.post(f"/api/proposals/{p['id']}/approved", headers=owner).json()[
        "result"
    ][0]
    edit = {
        "kind": "comments",
        "action": "update",
        "record_id": c["id"],
        "expected_version": 1,
        "data": {**target, "content": "First edit"},
    }
    first = propose(client, agent, edit, "first").json()
    second = propose(
        client, agent, {**edit, "data": {**target, "content": "Stale edit"}}, "second"
    ).json()
    assert (
        client.post(f"/api/proposals/{first['id']}/approved", headers=owner).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/proposals/{second['id']}/approved", headers=owner
        ).status_code
        == 409
    )
    saved = client.get(base + "/" + c["id"], headers=agent).json()
    assert saved["content"] == "First edit" and saved["version"] == 2
    pending = next(
        p
        for p in client.get("/api/proposals", headers=owner).json()
        if p["id"] == second["id"]
    )
    assert pending["status"] == "pending"

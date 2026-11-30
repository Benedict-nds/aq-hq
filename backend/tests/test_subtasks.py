"""Real task services, grants and atomic approvals against isolated fixture databases."""

from datetime import date

from sqlalchemy import select
from app import services
from app.db import SessionLocal
from app.models import Audit, Comment, Record, Membership
from test_workspace import create, update
from test_team import join


def setup(client, owner):
    project = create(client, owner, "projects", {"name": "Subtasks"})
    parent = task(client, owner, project, "Parent", estimate_hours="80")
    return project, parent


def task(client, owner, project, title, **values):
    return create(
        client, owner, "tasks", {"project_id": project["id"], "title": title, **values}
    )


def delete(client, owner, row):
    return client.request(
        "DELETE",
        "/api/records/tasks/" + row["id"],
        headers=owner,
        json={"expected_version": row["version"], "data": {}},
    )


def test_depth_self_parent_project_moves_and_detach(client, owner):
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Child", parent_task_id=parent["id"])
    assert (
        update(
            client, owner, parent, {**parent["data"], "parent_task_id": parent["id"]}
        ).status_code
        == 422
    )
    assert (
        update(
            client, owner, parent, {**parent["data"], "parent_task_id": child["id"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={
                "project_id": project["id"],
                "title": "Nested",
                "parent_task_id": child["id"],
            },
        ).status_code
        == 422
    )
    other = create(client, owner, "projects", {"name": "Other"})
    assert (
        update(
            client, owner, child, {**child["data"], "project_id": other["id"]}
        ).status_code
        == 422
    )
    assert (
        update(
            client, owner, parent, {**parent["data"], "project_id": other["id"]}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/records/tasks", headers=owner, params={"parent_task_id": parent["id"]}
        ).json()[0]["id"]
        == child["id"]
    )
    detached = update(
        client, owner, child, {**child["data"], "parent_task_id": None}
    ).json()
    assert detached["data"]["parent_task_id"] is None
    with SessionLocal() as db:
        entry = db.scalar(
            select(Audit).where(
                Audit.record_id == child["id"], Audit.action == "tasks.update"
            )
        )
        assert entry.detail["before"]["parent_task_id"] == parent["id"]
        assert entry.detail["after"]["parent_task_id"] is None


def test_completion_manual_reopen_and_hierarchy_dependency_cycles(client, owner):
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Child", parent_task_id=parent["id"])
    denied = update(client, owner, parent, {**parent["data"], "status": "done"})
    assert denied.status_code == 422 and "subtasks" in denied.text
    assert (
        update(
            client, owner, child, {**child["data"], "dependencies": [parent["id"]]}
        ).status_code
        == 422
    )
    child = update(client, owner, child, {**child["data"], "status": "done"}).json()
    assert (
        client.get("/api/records/tasks/" + parent["id"], headers=owner).json()["data"][
            "status"
        ]
        == "todo"
    )
    parent = update(client, owner, parent, {**parent["data"], "status": "done"}).json()
    assert (
        update(client, owner, child, {**child["data"], "status": "todo"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={
                "project_id": project["id"],
                "title": "New incomplete",
                "parent_task_id": parent["id"],
            },
        ).status_code
        == 422
    )
    # Attaching a task with an indirect dependency on the parent is also cyclic.
    project2, root = setup(client, owner)
    mid = task(client, owner, project2, "Middle", dependencies=[root["id"]])
    last = task(client, owner, project2, "Last", dependencies=[mid["id"]])
    assert (
        update(
            client, owner, last, {**last["data"], "parent_task_id": root["id"]}
        ).status_code
        == 422
    )


def test_delete_protects_children_dependencies_and_retains_comments(client, owner):
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Child", parent_task_id=parent["id"])
    comment = client.post(
        f"/api/records/tasks/{child['id']}/comments",
        headers=owner,
        json={"content": "Keep audit context"},
    )
    assert comment.status_code == 201
    assert delete(client, owner, parent).status_code == 422
    dependant = task(client, owner, project, "Waiter", dependencies=[child["id"]])
    assert delete(client, owner, child).status_code == 422
    assert delete(client, owner, dependant).status_code == 200
    assert delete(client, owner, child).status_code == 200
    assert (
        client.get("/api/records/tasks/" + child["id"], headers=owner).status_code
        == 404
    )
    assert delete(client, owner, parent).status_code == 200
    assert client.get("/api/records/tasks", headers=owner).json() == []
    with SessionLocal() as db:
        assert db.get(Record, child["id"]).deleted_at
        assert db.get(Comment, comment.json()["id"]).content == "Keep audit context"
        assert db.scalar(
            select(Audit).where(
                Audit.record_id == child["id"], Audit.action == "tasks.delete"
            )
        )


def test_leaf_rollup_uses_child_assignments_and_excludes_done_parents(client, owner):
    project, parent = setup(client, owner)
    member = create(
        client,
        owner,
        "team",
        {"name": "Engineer", "role": "Engineer", "hours_per_week": "40"},
    )
    parent = update(
        client, owner, parent, {**parent["data"], "assignee_id": member["id"]}
    ).json()
    child = task(
        client,
        owner,
        project,
        "Child",
        parent_task_id=parent["id"],
        assignee_id=member["id"],
        estimate_hours="5",
    )
    task(
        client,
        owner,
        project,
        "Standalone",
        assignee_id=member["id"],
        estimate_hours="3",
    )
    with SessionLocal() as db:
        assert services.workload(db, date(2026, 11, 30))[0]["unscheduled_hours"] == "8"
        assert len(services.leaf_tasks(services.active_tasks(db))) == 2
    assert (
        update(client, owner, child, {**child["data"], "status": "done"}).status_code
        == 200
    )
    with SessionLocal() as db:
        assert services.workload(db, date(2026, 11, 30))[0]["unscheduled_hours"] == "3"


def test_grants_viewer_member_and_suspended_members(client, owner):
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Child", parent_task_id=parent["id"])
    member = join(client, owner, "member@example.test", [project["id"]])
    viewer = join(client, owner, "viewer@example.test", [project["id"]], "viewer")
    outsider = join(client, owner, "outside@example.test", [])
    assert (
        client.get(
            "/api/records/tasks/" + child["id"], headers=outsider["headers"]
        ).status_code
        == 404
    )
    assert (
        update(
            client, viewer["headers"], child, {**child["data"], "status": "done"}
        ).status_code
        == 403
    )
    assert (
        update(
            client, member["headers"], child, {**child["data"], "parent_task_id": None}
        ).status_code
        == 403
    )
    assert (
        update(
            client, member["headers"], child, {**child["data"], "status": "done"}
        ).status_code
        == 200
    )
    assert delete(client, member["headers"], parent).status_code == 403
    with SessionLocal.begin() as db:
        db.get(Membership, member["mid"]).status = "suspended"
    assert client.get(
        "/api/records/tasks/" + child["id"], headers=member["headers"]
    ).status_code in (401, 403)


def proposal(client, agent, operations, key="subtask-proposal"):
    result = client.post(
        "/api/proposals",
        headers=agent,
        json={
            "request_key": key,
            "explanation": "Review these subtask changes",
            "operations": operations,
        },
    )
    assert result.status_code == 201, result.text
    return result.json()


def test_agent_pending_approval_idempotency_versions_and_atomicity(
    client, owner, agent
):
    project, parent = setup(client, owner)
    op = {
        "kind": "tasks",
        "action": "create",
        "data": {
            "project_id": project["id"],
            "title": "Agent child",
            "parent_task_id": parent["id"],
        },
    }
    p = proposal(client, agent, [op])
    assert proposal(client, agent, [op])["id"] == p["id"]
    assert len(client.get("/api/records/tasks", headers=owner).json()) == 1
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=agent).status_code
        == 403
    )
    # A changed parent invalidates the pending relationship snapshot.
    parent = update(
        client, owner, parent, {**parent["data"], "description": "Changed"}
    ).json()
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 409
    )
    p = proposal(client, agent, [op], "fresh-child")
    approved = client.post(f"/api/proposals/{p['id']}/approved", headers=owner)
    assert approved.status_code == 200, approved.text
    child = approved.json()["result"][0]
    detach = {
        "kind": "tasks",
        "action": "update",
        "record_id": child["id"],
        "expected_version": child["version"],
        "data": {**child["data"], "parent_task_id": None},
    }
    invalid = {
        "kind": "tasks",
        "action": "update",
        "record_id": parent["id"],
        "expected_version": parent["version"],
        "data": {**parent["data"], "parent_task_id": parent["id"]},
    }
    p = proposal(client, agent, [detach, invalid], "atomic-fail")
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 422
    )
    assert (
        client.get("/api/records/tasks/" + child["id"], headers=owner).json()["data"][
            "parent_task_id"
        ]
        == parent["id"]
    )
    p = proposal(client, agent, [detach], "detach")
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 200
    )
    # Permissions are rechecked, even after a valid proposal was submitted.
    p = proposal(client, agent, [op], "revoked")
    with SessionLocal.begin() as db:
        member = db.scalar(select(Membership).where(Membership.role == "owner"))
        member.agent_enabled = False
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 403
    )


def test_pending_comment_review_survives_task_deletion(client, owner, agent):
    project, parent = setup(client, owner)
    comment_op = {
        "kind": "comments",
        "action": "create",
        "data": {
            "record_kind": "tasks",
            "record_id": parent["id"],
            "content": "Agent note",
        },
    }
    pending = proposal(client, agent, [comment_op], "comment-create")
    applied = client.post(
        f"/api/proposals/{pending['id']}/approved", headers=owner
    ).json()["result"][0]
    edit = {
        "kind": "comments",
        "action": "update",
        "record_id": applied["id"],
        "expected_version": applied["version"],
        "data": {
            "record_kind": "tasks",
            "record_id": parent["id"],
            "content": "Changed note",
        },
    }
    pending = proposal(client, agent, [edit], "comment-update")
    assert delete(client, owner, parent).status_code == 200
    assert client.get("/api/proposals", headers=owner).status_code == 200
    assert (
        client.post(
            f"/api/proposals/{pending['id']}/approved", headers=owner
        ).status_code
        == 404
    )


def test_new_child_invalidates_proposal_and_stale_delete_fails(client, owner, agent):
    project, parent = setup(client, owner)
    operation = {
        "kind": "tasks",
        "action": "update",
        "record_id": parent["id"],
        "expected_version": parent["version"],
        "data": {**parent["data"], "description": "Reviewed graph"},
    }
    pending = proposal(client, agent, [operation], "new-child-snapshot")
    child = task(
        client, owner, project, "Added after review", parent_task_id=parent["id"]
    )
    assert (
        client.post(
            f"/api/proposals/{pending['id']}/approved", headers=owner
        ).status_code
        == 409
    )
    updated = update(
        client, owner, child, {**child["data"], "description": "New revision"}
    ).json()
    assert delete(client, owner, child).status_code == 409
    assert delete(client, owner, updated).status_code == 200


def test_agent_task_delete_requires_owner_and_checks_parent_children(
    client, owner, agent
):
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Child", parent_task_id=parent["id"])
    pending = proposal(
        client,
        agent,
        [
            {
                "kind": "tasks",
                "action": "delete",
                "record_id": parent["id"],
                "expected_version": parent["version"],
                "data": {},
            }
        ],
        "delete-parent",
    )
    assert (
        client.post(
            f"/api/proposals/{pending['id']}/approved", headers=owner
        ).status_code
        == 422
    )
    pending = proposal(
        client,
        agent,
        [
            {
                "kind": "tasks",
                "action": "delete",
                "record_id": child["id"],
                "expected_version": child["version"],
                "data": {},
            }
        ],
        "delete-child",
    )
    assert (
        client.request(
            "DELETE",
            "/api/records/tasks/" + child["id"],
            headers=agent,
            json={"expected_version": child["version"], "data": {}},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/proposals/{pending['id']}/approved", headers=owner
        ).status_code
        == 200
    )


def test_parent_reference_cannot_be_blank(client, owner):
    project, parent = setup(client, owner)
    assert (
        update(
            client, owner, parent, {**parent["data"], "parent_task_id": "  "}
        ).status_code
        == 422
    )


def test_concurrent_attachment_and_parent_completion_are_serialized(client, owner):
    import pytest
    from concurrent.futures import ThreadPoolExecutor
    from app.db import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL cross-record concurrency")
    project, parent = setup(client, owner)
    child = task(client, owner, project, "Unattached child")

    def attach_or_complete(which):
        if which:
            return update(
                client, owner, child, {**child["data"], "parent_task_id": parent["id"]}
            ).status_code
        return update(
            client, owner, parent, {**parent["data"], "status": "done"}
        ).status_code

    with ThreadPoolExecutor(2) as executor:
        assert sorted(executor.map(attach_or_complete, [0, 1])) == [200, 422]

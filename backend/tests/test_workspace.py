from sqlalchemy.orm.exc import StaleDataError
import pytest
from app.db import SessionLocal
from app.models import Record


def create(client, owner, kind, data):
    response = client.post("/api/records/" + kind, headers=owner, json=data)
    assert response.status_code == 201, response.text
    return response.json()


def update(client, owner, row, data, version=None):
    return client.put(
        f"/api/records/{row['kind']}/{row['id']}",
        headers=owner,
        json={"expected_version": version or row["version"], "data": data},
    )


def test_auth_and_agent_boundary(client, owner, agent):
    assert client.get("/api/records/projects").status_code == 401
    assert (
        client.get(
            "/api/records/projects", headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"email": "owner@example.com", "password": "wrong"}
        ).status_code
        == 401
    )
    assert client.get("/api/records/projects", headers=agent).status_code == 200
    assert (
        client.post(
            "/api/records/projects", headers=agent, json={"name": "Denied"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/proposals",
            headers=owner,
            json={
                "request_key": "x",
                "explanation": "Create a project",
                "operations": [
                    {"kind": "projects", "action": "create", "data": {"name": "No"}}
                ],
            },
        ).status_code
        == 403
    )


def test_rate_limit(client):
    for i in range(10):
        assert (
            client.post(
                "/api/auth/login", json={"email": "none", "password": "wrong"}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/auth/login", json={"email": "none", "password": "wrong"}
        ).status_code
        == 429
    )


def test_project_scope_and_persistence(client, owner):
    p = create(
        client,
        owner,
        "projects",
        {
            "name": "Pharmacy",
            "category": "internal",
            "success_criteria": "Pilot completed",
        },
    )
    scope = create(
        client,
        owner,
        "scopes",
        {
            "project_id": p["id"],
            "title": "API scope",
            "scope_type": "technical",
            "architecture": "FastAPI services",
            "acceptance_criteria": "No overselling",
        },
    )
    assert scope["data"]["architecture"] == "FastAPI services"
    assert (
        client.get(
            "/api/records/scopes", headers=owner, params={"project_id": p["id"]}
        ).json()[0]["id"]
        == scope["id"]
    )
    with SessionLocal() as db:
        assert (
            db.get(Record, scope["id"]).data["acceptance_criteria"] == "No overselling"
        )
    assert (
        client.post(
            "/api/records/scopes",
            headers=owner,
            json={"project_id": "missing", "title": "Invalid"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/records/projects", headers=owner, json={"name": "  "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/records/projects",
            headers=owner,
            json={"name": "X", "injected": "bad"},
        ).status_code
        == 422
    )


def test_costs_are_decimal_and_currencies_separate(client, owner):
    p = create(client, owner, "projects", {"name": "Cost pilot"})
    c = create(
        client,
        owner,
        "costing",
        {
            "project_id": p["id"],
            "title": "Estimate",
            "lines": [{"label": "Engineer", "quantity": "3", "unit_cost": "0.10"}],
            "contingency_percent": "10",
            "markup_percent": "20",
        },
    )
    assert c["data"]["totals"] == {
        "subtotal": "0.30",
        "contingency": "0.03",
        "estimated_cost": "0.33",
        "markup": "0.07",
        "proposed_price": "0.40",
    }
    assert (
        client.post(
            "/api/records/costing",
            headers=owner,
            json={
                "project_id": p["id"],
                "title": "Bad",
                "lines": [{"label": "X", "quantity": -1, "unit_cost": 10}],
            },
        ).status_code
        == 422
    )


def test_version_conflict(client, owner):
    p = create(client, owner, "projects", {"name": "Original"})
    r = update(client, owner, p, {**p["data"], "name": "Updated"})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert (
        update(client, owner, p, {**p["data"], "name": "Lost update"}).status_code
        == 409
    )
    assert (
        client.get("/api/records/projects/" + p["id"], headers=owner).json()["data"][
            "name"
        ]
        == "Updated"
    )


def test_sqlalchemy_concurrent_stale_guard(client, owner):
    p = create(client, owner, "projects", {"name": "Concurrent"})
    with SessionLocal() as a, SessionLocal() as b:
        first = a.get(Record, p["id"])
        second = b.get(Record, p["id"])
        first.data = {**first.data, "name": "First"}
        a.commit()
        second.data = {**second.data, "name": "Second"}
        with pytest.raises(StaleDataError):
            b.commit()


def test_dependencies_and_assignments(client, owner):
    p = create(client, owner, "projects", {"name": "Planning"})
    other = create(client, owner, "projects", {"name": "Other"})
    m = create(
        client,
        owner,
        "team",
        {"name": "Engineer", "role": "Backend", "hours_per_week": 20},
    )
    a = create(
        client,
        owner,
        "tasks",
        {"project_id": p["id"], "title": "Foundation", "assignee_id": m["id"]},
    )
    b = create(
        client,
        owner,
        "tasks",
        {"project_id": p["id"], "title": "Build", "dependencies": [a["id"]]},
    )
    assert (
        update(client, owner, a, {**a["data"], "dependencies": [b["id"]]}).status_code
        == 422
    )
    assert (
        update(client, owner, b, {**b["data"], "status": "in_progress"}).status_code
        == 422
    )
    assert (
        update(client, owner, b, {**b["data"], "project_id": other["id"]}).status_code
        == 422
    )
    done = update(client, owner, a, {**a["data"], "status": "done"}).json()
    active = update(client, owner, b, {**b["data"], "status": "in_progress"})
    assert active.status_code == 200
    assert (
        update(client, owner, done, {**done["data"], "status": "todo"}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={
                "project_id": p["id"],
                "title": "Invalid owner",
                "assignee_id": "missing",
            },
        ).status_code
        == 404
    )


def test_milestone_project_consistency(client, owner):
    a = create(client, owner, "projects", {"name": "A"})
    b = create(client, owner, "projects", {"name": "B"})
    milestone = create(
        client, owner, "milestones", {"project_id": a["id"], "title": "MVP"}
    )
    assert (
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={
                "project_id": b["id"],
                "title": "Wrong",
                "milestone_id": milestone["id"],
            },
        ).status_code
        == 422
    )
    create(
        client,
        owner,
        "tasks",
        {"project_id": a["id"], "title": "Correct", "milestone_id": milestone["id"]},
    )
    assert (
        update(
            client, owner, milestone, {**milestone["data"], "project_id": b["id"]}
        ).status_code
        == 422
    )


def test_workload_cross_project_and_unscheduled(client, owner):
    p = create(client, owner, "projects", {"name": "A"})
    q = create(client, owner, "projects", {"name": "B"})
    m = create(
        client,
        owner,
        "team",
        {"name": "Person", "role": "Developer", "hours_per_week": 10},
    )
    create(
        client,
        owner,
        "tasks",
        {
            "project_id": p["id"],
            "title": "Scheduled",
            "assignee_id": m["id"],
            "estimate_hours": "20",
            "start_date": "2026-11-23",
            "due_date": "2026-11-27",
        },
    )
    create(
        client,
        owner,
        "tasks",
        {
            "project_id": q["id"],
            "title": "Unscheduled",
            "assignee_id": m["id"],
            "estimate_hours": "5",
        },
    )
    result = client.get("/api/workload?week_start=2026-11-23", headers=owner).json()[
        "members"
    ][0]
    assert result["allocated_hours"] == "20.00" and result["unscheduled_hours"] == "5"
    assert result["over_capacity"] is True
    assert (
        client.get("/api/workload?week_start=2026-11-24", headers=owner).status_code
        == 422
    )
    assert (
        client.post(
            "/api/records/tasks",
            headers=owner,
            json={
                "project_id": p["id"],
                "title": "Bad dates",
                "start_date": "2026-11-27",
                "due_date": "2026-11-23",
            },
        ).status_code
        == 422
    )


def test_proposal_approve_idempotent_and_audited(client, owner, agent):
    payload = {
        "request_key": "first-project",
        "explanation": "Create the first AQ project",
        "operations": [
            {"kind": "projects", "action": "create", "data": {"name": "Agent project"}}
        ],
    }
    p = client.post("/api/proposals", headers=agent, json=payload).json()
    assert client.get("/api/records/projects", headers=owner).json() == []
    assert (
        client.post("/api/proposals", headers=agent, json=payload).json()["id"]
        == p["id"]
    )
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=agent).status_code
        == 403
    )
    approved = client.post(f"/api/proposals/{p['id']}/approved", headers=owner)
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 200
    )
    assert len(client.get("/api/records/projects", headers=owner).json()) == 1
    audit = client.get("/api/audit", headers=owner).json()
    assert len([x for x in audit if x["action"] == "projects.create"]) == 1
    assert (
        next(x for x in audit if x["action"] == "projects.create")["actor"]
        == "agent/approved-by:owner@example.com"
    )
    payload["operations"][0]["data"]["name"] = "Different"
    assert client.post("/api/proposals", headers=agent, json=payload).status_code == 409


def test_proposal_rolls_back_every_operation(client, owner, agent):
    payload = {
        "request_key": "rollback",
        "explanation": "Batch with invalid project reference",
        "operations": [
            {
                "kind": "projects",
                "action": "create",
                "data": {"name": "Must roll back"},
            },
            {
                "kind": "tasks",
                "action": "create",
                "data": {"project_id": "missing", "title": "Invalid"},
            },
        ],
    }
    p = client.post("/api/proposals", headers=agent, json=payload).json()
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 404
    )
    assert client.get("/api/records/projects", headers=owner).json() == []
    assert client.get("/api/proposals", headers=owner).json()[0]["status"] == "pending"
    assert not any(
        x["action"] == "projects.create"
        for x in client.get("/api/audit", headers=owner).json()
    )


def test_stale_agent_proposal_and_rejection(client, owner, agent):
    row = create(client, owner, "projects", {"name": "Original"})
    payload = {
        "request_key": "stale",
        "explanation": "Change the project name",
        "operations": [
            {
                "kind": "projects",
                "action": "update",
                "record_id": row["id"],
                "expected_version": 1,
                "data": {**row["data"], "name": "Agent edit"},
            }
        ],
    }
    p = client.post("/api/proposals", headers=agent, json=payload).json()
    assert (
        update(client, owner, row, {**row["data"], "name": "Human edit"}).status_code
        == 200
    )
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 409
    )
    assert (
        client.post(f"/api/proposals/{p['id']}/rejected", headers=owner).status_code
        == 200
    )
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=owner).status_code
        == 409
    )

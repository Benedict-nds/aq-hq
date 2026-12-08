"""Withdrawal never executes operations or grants owner authority."""
from sqlalchemy import select, func
from app.db import SessionLocal
from app.models import Audit, Proposal, Record, Membership
from test_workspace import create
from test_team import join


def pending(client, owner, agent):
    project = create(client, owner, "projects", {"name": "Unchanged"})
    response = client.post("/api/proposals", headers=agent, json={
        "request_key": "withdraw-test", "explanation": "Pending update", "operations": [{
            "kind": "projects", "action": "update", "record_id": project["id"],
            "expected_version": project["version"], "data": {**project["data"], "name": "Never applied"},
        }],
    })
    assert response.status_code == 201, response.text
    return project, response.json()


def test_withdraw_is_versioned_idempotent_and_never_applies(client, owner, agent):
    project, p = pending(client, owner, agent)
    project = client.get(f'/api/records/projects/{project["id"]}', headers=owner).json()
    url = f'/api/proposals/{p["id"]}/withdraw'
    assert client.post(url, json={"expected_version": 1}).status_code == 401
    assert client.post(url, headers=owner, json={"expected_version": 1}).status_code == 403
    assert client.post(url, headers=agent, json={"expected_version": 99}).status_code == 409
    first = client.post(url, headers=agent, json={"expected_version": p["version"]})
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "withdrawn"
    assert first.json()["version"] == p["version"] + 1
    assert client.post(url, headers=agent, json={"expected_version": 1}).json() == first.json()
    assert client.get(f'/api/records/projects/{project["id"]}', headers=owner).json() == project
    assert client.post(f'/api/proposals/{p["id"]}/approved', headers=owner).status_code == 409
    assert client.post(f'/api/proposals/{p["id"]}/rejected', headers=agent).status_code == 403
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Audit).where(Audit.action == "proposal.withdrawn")) == 1
        assert db.scalar(select(func.count()).select_from(Record)) == 1


def test_different_user_and_different_agent_identity_cannot_withdraw(client, owner, agent):
    project, p = pending(client, owner, agent)
    other = join(client, owner, "other@example.test", [project["id"]])
    url = f'/api/proposals/{p["id"]}/withdraw'
    assert client.post(url, headers=other["agent"], json={"expected_version": 1}).status_code == 404
    with SessionLocal.begin() as db:
        proposal = db.get(Proposal, p["id"])
        proposal.agent_identity = "another-agent-identity"
    assert client.post(url, headers=agent, json={"expected_version": 2}).status_code == 404


def test_terminal_proposals_and_suspended_initiators_cannot_withdraw(client, owner, agent):
    project, p = pending(client, owner, agent)
    assert client.post(f'/api/proposals/{p["id"]}/rejected', headers=owner).status_code == 200
    assert client.post(f'/api/proposals/{p["id"]}/withdraw', headers=agent, json={"expected_version": 2}).status_code == 409
    with SessionLocal.begin() as db:
        member = db.scalar(select(Membership))
        member.status = "suspended"
    assert client.post(f'/api/proposals/{p["id"]}/withdraw', headers=agent, json={"expected_version": 2}).status_code == 403


def test_withdrawal_is_registered_as_a_write_tool():
    import anyio
    from app.mcp.server import create_server
    tools = anyio.run(create_server().list_tools)
    tool = next(t for t in tools if t.name == "withdraw_proposal")
    assert not tool.annotations.readOnlyHint
    assert tool.annotations.idempotentHint


def test_concurrent_approval_and_withdrawal_have_only_one_winner(client, owner, agent):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi import HTTPException
    from app import access, services
    project, p = pending(client, owner, agent)
    barrier = Barrier(2)

    def change(withdraw):
        try:
            with SessionLocal.begin() as db:
                principal = access.principal_for(db, p["initiating_user_id"], agent=withdraw, identity_id="legacy-local-agent" if withdraw else None)
                barrier.wait(timeout=10)
                if withdraw:
                    return services.withdraw(db, p["id"], p["version"], principal)["status"]
                return services.decide(db, p["id"], "approved", principal)["status"]
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(change, [True, False]))
    with SessionLocal() as db:
        final = db.get(Proposal, p["id"])
        record = db.get(Record, project["id"])
        assert sorted(str(x) for x in results) in (["409", "approved"], ["409", "withdrawn"])
        assert record.data["name"] == ("Never applied" if final.status == "approved" else "Unchanged")
        assert record.version == (2 if final.status == "approved" else 1)

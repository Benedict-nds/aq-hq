from sqlalchemy import select
from app.db import SessionLocal
from app.models import Record, Proposal, ReferenceNumber
from test_workspace import create, update


def test_references_stable_across_updates_and_proposal_retries(client, owner, agent):
    p = create(client, owner, "projects", {"name": "Original"})
    task = create(client, owner, "tasks", {"project_id": p["id"], "title": "Delivery"})
    assert task["reference"] == f'Task #{task["reference_number"]}'
    assert p["reference_number"] != task["reference_number"]
    changed = update(client, owner, task, {**task["data"], "title": "Updated"}).json()
    assert changed["reference"] == task["reference"]
    payload = {"request_key": "stable-reference", "explanation": "Review this update", "operations": [{"kind": "tasks", "action": "update", "record_id": task["id"], "expected_version": changed["version"], "data": changed["data"]}]}
    response = client.post("/api/proposals", headers=agent, json=payload)
    assert response.status_code == 201, response.text
    first = response.json()
    again = client.post("/api/proposals", headers=agent, json=payload).json()
    assert first["reference"] == again["reference"] == f'Proposal #{first["reference_number"]}'
    assert len({p["reference_number"], task["reference_number"], first["reference_number"]}) == 3
    with SessionLocal() as db:
        assert len(db.scalars(select(ReferenceNumber)).all()) == 3


def test_reference_numbers_are_server_generated(client, owner):
    r = client.post("/api/records/projects", headers=owner, json={"name": "No override", "reference_number": 999})
    assert r.status_code == 422

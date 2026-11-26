from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import select

from . import access
from .db import lock_workspace
from .models import Audit, Proposal, Record, now
from .schemas import SCHEMAS, Operation, ProposalInput


def fail(message, code=422):
    raise HTTPException(code, message)


def get_record(db, kind, record_id):
    record = db.get(Record, record_id)
    if not record or record.kind != kind:
        fail("Record not found", 404)
    return record


def audit(db, actor, action, record_id, detail, principal=None):
    source = principal or actor
    if isinstance(source, access.Principal):
        detail = {
            **detail,
            "initiating_user_id": source.user_id,
            "agent_identity": source.identity_id if source.agent else None,
        }
    db.add(Audit(actor=str(actor), action=action, record_id=record_id, detail=detail))


def public(record):
    data = dict(record.data)
    if record.kind == "costing":
        money = lambda x: str(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        subtotal = sum(
            (Decimal(x["quantity"]) * Decimal(x["unit_cost"]) for x in data["lines"]),
            Decimal(0),
        )
        subtotal = Decimal(money(subtotal))
        contingency = Decimal(
            money(subtotal * Decimal(data["contingency_percent"]) / 100)
        )
        total = subtotal + contingency
        markup = Decimal(money(total * Decimal(data["markup_percent"]) / 100))
        data["totals"] = {
            "subtotal": money(subtotal),
            "contingency": money(contingency),
            "estimated_cost": money(total),
            "markup": money(markup),
            "proposed_price": money(total + markup),
        }
    return {
        "id": record.id,
        "kind": record.kind,
        "version": record.version,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "data": data,
    }


def list_records(db, kind, project_id=None, identity=None):
    if kind not in SCHEMAS:
        fail("Unknown record type", 404)
    if (
        identity is not None
        and kind in ("team", "costing")
        and access.membership(db, identity).role != "owner"
    ):
        fail("Workspace capacity and costing are owner-only", 403)
    records = db.scalars(
        select(Record).where(Record.kind == kind).order_by(Record.created_at.desc())
    ).all()
    return [
        public(r)
        for r in records
        if (project_id is None or r.data.get("project_id") == project_id)
        and (identity is None or access.can_read(db, r, identity))
    ]


def validate_links(db, kind, data, record_id=None):
    if "project_id" in data:
        get_record(db, "projects", data["project_id"])
    if kind != "tasks":
        return
    if data["assignee_id"]:
        get_record(db, "team", data["assignee_id"])
    if data["milestone_id"]:
        milestone = get_record(db, "milestones", data["milestone_id"])
        if milestone.data["project_id"] != data["project_id"]:
            fail("Milestone must belong to the task's project")

    def visit(task_id, path):
        if task_id == record_id or task_id in path:
            fail("Task dependencies cannot contain cycles")
        task = get_record(db, "tasks", task_id)
        if task.data["project_id"] != data["project_id"]:
            fail("Dependencies must belong to the same project")
        for dep in task.data["dependencies"]:
            visit(dep, path | {task_id})

    for dep in data["dependencies"]:
        visit(dep, set())
    if data["status"] in ("in_progress", "done"):
        for dep in data["dependencies"]:
            if get_record(db, "tasks", dep).data["status"] != "done":
                fail("Complete dependencies before starting or completing this task")
    # Do not allow edits to invalidate records that already reference this task.
    if record_id:
        for candidate in db.scalars(select(Record).where(Record.kind == "tasks")):
            if (
                candidate.id == record_id
                or record_id not in candidate.data["dependencies"]
            ):
                continue
            if candidate.data["project_id"] != data["project_id"]:
                fail("Cannot move a task referenced by another project task")
            if (
                candidate.data["status"] in ("in_progress", "done")
                and data["status"] != "done"
            ):
                fail("Active dependent tasks require this task to stay completed")


def mutate(db, op: Operation, actor, principal=None):
    lock_workspace(db)
    identity = principal or actor
    if op.kind != "comments":
        # Normalize defaults before comparing the member's permitted task fields.
        normalized = SCHEMAS[op.kind].model_validate(op.data).model_dump(mode="json")
        op = op.model_copy(update={"data": normalized})
    access.operation(db, op, identity)
    if op.kind == "comments":
        from . import comments

        return comments.mutate(db, op, principal or actor, actor)
    lock_workspace(db)
    model = SCHEMAS[op.kind]
    data = model.model_validate(op.data).model_dump(mode="json")
    validate_links(db, op.kind, data, op.record_id)
    if op.action == "create":
        record = Record(kind=op.kind, data=data)
        db.add(record)
        before = None
    else:
        record = get_record(db, op.kind, op.record_id)
        if record.version != op.expected_version:
            fail("Record changed. Refresh and review the current version.", 409)
        before = dict(record.data)
        if op.kind == "milestones" and before["project_id"] != data["project_id"]:
            if any(
                r.data.get("milestone_id") == record.id
                for r in db.scalars(select(Record).where(Record.kind == "tasks"))
            ):
                fail("Cannot move a milestone with assigned tasks")
        record.data = data
        record.updated_at = now()
    db.flush()
    audit(
        db,
        actor,
        f"{op.kind}.{op.action}",
        record.id,
        {
            "before": before,
            "after": data,
            "approved_by": str(actor) if principal is not None else None,
        },
        principal=identity,
    )
    return public(record)


def propose(db, payload: ProposalInput, identity="agent"):
    lock_workspace(db)
    member = access.membership(db, identity)
    if not access.is_agent(identity):
        fail("Only agents submit proposals", 403)
    from hashlib import sha256

    scoped_key = sha256(
        (member.user_id + ":" + payload.request_key).encode()
    ).hexdigest()
    existing = db.scalar(select(Proposal).where(Proposal.request_key == scoped_key))
    operations = [x.model_dump(mode="json") for x in payload.operations]
    if existing is None:
        existing = db.scalar(
            select(Proposal).where(
                Proposal.request_key == payload.request_key,
                Proposal.initiating_user_id == member.user_id,
                Proposal.agent_identity == "legacy-local-agent",
            )
        )
    if existing:
        if not visible_proposal(db, existing, identity):
            fail("Proposal not found", 404)
        if (
            existing.operations != operations
            or existing.explanation != payload.explanation
        ):
            fail("Request key already belongs to a different proposal", 409)
        return proposal_public(existing, db)
    # Validate shapes now; references and versions are checked again when approved.
    for op in payload.operations:
        if op.kind == "comments":
            from . import comments

            comments.validate(db, op, identity)
        else:
            data = SCHEMAS[op.kind].model_validate(op.data).model_dump(mode="json")
            access.operation(db, op.model_copy(update={"data": data}), identity)
    proposal = Proposal(
        request_key=scoped_key,
        initiating_user_id=member.user_id,
        agent_identity=getattr(identity, "identity_id", None) or "legacy-local-agent",
        explanation=payload.explanation,
        operations=operations,
    )
    db.add(proposal)
    db.flush()
    audit(db, identity, "proposal.created", proposal.id, {"operations": operations})
    return proposal_public(proposal, db)


def proposal_public(p, db=None):
    return {
        "initiating_user_id": p.initiating_user_id,
        "agent_identity": p.agent_identity,
        "comment_context": {
            op["record_id"]: comments_context(db, op)
            for op in p.operations
            if db is not None and op["kind"] == "comments" and op.get("record_id")
        },
        "id": p.id,
        "explanation": p.explanation,
        "operations": p.operations,
        "status": p.status,
        "result": p.result,
        "created_at": p.created_at.isoformat(),
    }


def decide(db, proposal_id, decision, actor):
    lock_workspace(db)
    access.require_owner(db, actor)
    proposal = db.scalar(
        select(Proposal).where(Proposal.id == proposal_id).with_for_update()
    )
    if not proposal:
        fail("Proposal not found", 404)
    if proposal.status != "pending":
        if proposal.status == decision:
            return proposal_public(proposal, db)
        fail("Proposal already decided", 409)
    if decision == "approved":
        principal = access.principal_for(
            db, proposal.initiating_user_id, True, proposal.agent_identity
        )
        proposal.result = [
            mutate(
                db,
                Operation.model_validate(op),
                f"agent/approved-by:{actor}",
                principal=principal,
            )
            for op in proposal.operations
        ]
    proposal.status = decision
    db.flush()
    audit(db, actor, f"proposal.{decision}", proposal.id, {})
    return proposal_public(proposal, db)


def workload(db, week_start: date):
    # Estimates are spread evenly over weekdays in a task's explicit date range.
    week_end = week_start + timedelta(days=6)
    tasks = [
        r
        for r in db.scalars(select(Record).where(Record.kind == "tasks"))
        if r.data["status"] != "done"
    ]
    output = []
    for member in db.scalars(select(Record).where(Record.kind == "team")):
        allocated = Decimal(0)
        unscheduled = Decimal(0)
        for task in tasks:
            d = task.data
            if d["assignee_id"] != member.id:
                continue
            hours = Decimal(d["estimate_hours"])
            if not d["start_date"] or not d["due_date"]:
                unscheduled += hours
                continue
            start, end = (
                date.fromisoformat(d["start_date"]),
                date.fromisoformat(d["due_date"]),
            )
            all_days = [
                start + timedelta(days=i) for i in range((end - start).days + 1)
            ]
            working = [day for day in all_days if day.weekday() < 5]
            if not working:
                unscheduled += hours
                continue
            overlap = sum(week_start <= day <= week_end for day in working)
            allocated += hours * overlap / len(working)
        capacity = Decimal(member.data["hours_per_week"])
        output.append(
            {
                "id": member.id,
                "name": member.data["name"],
                "role": member.data["role"],
                "capacity_hours": str(capacity),
                "allocated_hours": str(allocated.quantize(Decimal("0.01"))),
                "unscheduled_hours": str(unscheduled),
                "over_capacity": allocated > capacity,
            }
        )
    return output


def comments_context(db, op):
    from . import comments

    comment = comments.find(
        db,
        op["data"]["record_kind"],
        op["data"]["record_id"],
        op["record_id"],
        context_owner(db),
    )
    return comments.public(db, comment, context_owner(db))


def context_owner(db):
    # Only called AFTER proposal visibility has been authorized by REST.
    from .models import Membership

    member = db.scalar(
        select(Membership).where(
            Membership.role == "owner", Membership.status == "active"
        )
    )
    return access.principal_for(db, member.user_id)


def visible_proposal(db, p, identity):
    member = access.membership(db, identity)
    if member.role == "owner":
        return True
    if p.initiating_user_id != member.user_id:
        return False
    for op in p.operations:
        try:
            if op["kind"] == "comments":
                access.read(
                    db, op["data"]["record_kind"], op["data"]["record_id"], identity
                )
            elif op.get("record_id"):
                access.read(db, op["kind"], op["record_id"], identity)
            elif op["data"].get("project_id"):
                access.read(db, "projects", op["data"]["project_id"], identity)
            else:
                return False
        except HTTPException:
            return False
    return True

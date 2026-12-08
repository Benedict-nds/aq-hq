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
    if not record or record.kind != kind or record.deleted_at:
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


REFERENCE_LABELS = {"projects": "Project", "tasks": "Task", "team": "Team member", "scopes": "Scope", "costing": "Cost sheet", "milestones": "Milestone"}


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
    if record.kind == "tasks":
        data.setdefault("parent_task_id", None)
    return {
        "id": record.id,
        "reference_number": record.reference_number,
        "reference": f"{REFERENCE_LABELS[record.kind]} #{record.reference_number}",
        "kind": record.kind,
        "version": record.version,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "data": data,
    }


def list_records(db, kind, project_id=None, identity=None, parent_task_id=None):
    if kind not in SCHEMAS:
        fail("Unknown record type", 404)
    if (
        identity is not None
        and kind in ("team", "costing")
        and access.membership(db, identity).role != "owner"
    ):
        fail("Workspace capacity and costing are owner-only", 403)
    records = db.scalars(
        select(Record)
        .where(Record.kind == kind, Record.deleted_at.is_(None))
        .order_by(Record.created_at.desc())
    ).all()
    return [
        public(r)
        for r in records
        if (project_id is None or r.data.get("project_id") == project_id)
        and (
            parent_task_id is None
            or (kind == "tasks" and r.data.get("parent_task_id") == parent_task_id)
        )
        and (identity is None or access.can_read(db, r, identity))
    ]


def validate_links(db, kind, data, record_id=None):
    if "project_id" in data:
        get_record(db, "projects", data["project_id"])
    if kind != "tasks":
        return
    validate_hierarchy(db, data, record_id)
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
        for candidate in db.scalars(
            select(Record).where(Record.kind == "tasks", Record.deleted_at.is_(None))
        ):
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


def active_tasks(db):
    return list(
        db.scalars(
            select(Record).where(Record.kind == "tasks", Record.deleted_at.is_(None))
        )
    )


def leaf_tasks(tasks):
    parents = {
        t.data.get("parent_task_id") for t in tasks if t.data.get("parent_task_id")
    }
    return [t for t in tasks if t.id not in parents]


def validate_hierarchy(db, data, record_id=None):
    # Evaluate the proposed graph, not stale persisted relationships. Parent completion
    # implicitly waits for all children, so include those edges in dependency cycles.
    graph = {r.id: r.data for r in active_tasks(db)}
    key = record_id or "__new_task__"
    graph[key] = data
    for task_id, task in graph.items():
        parent_id = task.get("parent_task_id")
        if parent_id:
            parent = graph.get(parent_id)
            if not parent or parent_id == task_id:
                fail("Parent must be another existing task")
            if parent["project_id"] != task["project_id"]:
                fail("Parent and subtask must belong to the same project")
            if parent.get("parent_task_id"):
                fail("Only one level of subtasks is supported")
            if parent["status"] == "done" and task["status"] != "done":
                fail(
                    "Complete all subtasks before completing the parent; reopen the parent before adding or reopening incomplete subtasks"
                )
    edges = {
        task_id: list(task.get("dependencies", [])) for task_id, task in graph.items()
    }
    for task_id, task in graph.items():
        if task.get("parent_task_id"):
            edges[task["parent_task_id"]].append(task_id)
    visiting, visited = set(), set()

    def visit(task_id):
        if task_id in visiting:
            fail("Task hierarchy and dependencies cannot contain cycles")
        if task_id in visited:
            return
        visiting.add(task_id)
        for dep in edges.get(task_id, []):
            visit(dep)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in graph:
        visit(task_id)


def delete_task(db, op, actor, identity):
    record = get_record(db, "tasks", op.record_id)
    if record.version != op.expected_version:
        fail("Record changed. Refresh and review the current version.", 409)
    for candidate in active_tasks(db):
        if candidate.data.get("parent_task_id") == record.id:
            fail("Detach or explicitly delete all subtasks before deleting this parent")
        if record.id in candidate.data.get("dependencies", []):
            fail("Remove task dependencies before deleting this task")
    before = dict(record.data)
    record.deleted_at = now()
    record.updated_at = now()
    db.flush()
    audit(
        db,
        actor,
        "tasks.delete",
        record.id,
        {"before": before, "after": None},
        principal=identity,
    )
    return {**public(record), "deleted": True}


def mutate(db, op: Operation, actor, principal=None):
    lock_workspace(db)
    identity = principal or actor
    if op.kind.startswith("github_"):
        from . import github_service as github

        return (
            github.enqueue(db, op.data, identity)
            if op.kind == "github_issue"
            else github.link_task(db, op.data, identity)
        )
    if op.kind != "comments" and op.action != "delete":
        # Normalize defaults before comparing the member's permitted task fields.
        normalized = SCHEMAS[op.kind].model_validate(op.data).model_dump(mode="json")
        op = op.model_copy(update={"data": normalized})
    access.operation(db, op, identity)
    if op.kind == "tasks" and op.action == "delete":
        return delete_task(db, op, actor, identity)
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
                for r in db.scalars(
                    select(Record).where(
                        Record.kind == "tasks", Record.deleted_at.is_(None)
                    )
                )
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


def hierarchy_versions(db, op):
    roots = {op.record_id, op.data.get("parent_task_id")} - {None}
    if op.record_id:
        roots.add(get_record(db, "tasks", op.record_id).data.get("parent_task_id"))
    roots.discard(None)
    return {
        t.id: t.version
        for t in active_tasks(db)
        if t.id in roots or t.data.get("parent_task_id") in roots
    }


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
        if [
            {k: v for k, v in item.items() if k != "hierarchy_versions"}
            for item in existing.operations
        ] != [
            {k: v for k, v in item.items() if k != "hierarchy_versions"}
            for item in operations
        ] or existing.explanation != payload.explanation:
            fail("Request key already belongs to a different proposal", 409)
        return proposal_public(existing, db)
    # Validate shapes now; references and versions are checked again when approved.
    for op in payload.operations:
        if op.kind.startswith("github_"):
            from . import github_service as github

            (
                github.validate_issue
                if op.kind == "github_issue"
                else github.validate_link
            )(db, op.data, identity)
        elif op.kind == "comments":
            from . import comments

            comments.validate(db, op, identity)
        else:
            data = (
                {}
                if op.action == "delete"
                else SCHEMAS[op.kind].model_validate(op.data).model_dump(mode="json")
            )
            access.operation(db, op.model_copy(update={"data": data}), identity)
    for op, stored in zip(payload.operations, operations):
        if op.kind == "tasks":
            stored["hierarchy_versions"] = hierarchy_versions(db, op)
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
        "version": p.version,
        "reference_number": p.reference_number,
        "reference": f"Proposal #{p.reference_number}",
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
    if not visible_proposal(db, proposal, actor):
        fail("Proposal not found", 404)
    if proposal.status != "pending":
        if proposal.status == decision:
            return proposal_public(proposal, db)
        fail("Proposal already decided", 409)
    if decision == "approved":
        principal = access.principal_for(
            db, proposal.initiating_user_id, True, proposal.agent_identity
        )
        for value in proposal.operations:
            operation = Operation.model_validate(value)
            if operation.kind.startswith("github_"):
                from .github_service import repository

                repository(db, operation.data["repository_link_id"], actor, True)
            if operation.kind == "tasks" and operation.hierarchy_versions is not None:
                if hierarchy_versions(db, operation) != operation.hierarchy_versions:
                    fail(
                        "Task hierarchy changed. Submit a fresh proposal for owner review.",
                        409,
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


def withdraw(db, proposal_id, expected_version, identity):
    """Cancel only the exact initiating agent's proposal, without applying operations.

    Withdrawal deliberately does not require a live GitHub authorization or the
    proposal's former project grants: it returns no private operation content.
    """
    lock_workspace(db)
    if not access.is_agent(identity):
        fail("Only the initiating agent can withdraw its proposal", 403)
    member = access.membership(db, identity)
    proposal = db.scalar(select(Proposal).where(Proposal.id == proposal_id).with_for_update())
    agent_identity = getattr(identity, "identity_id", None) or "legacy-local-agent"
    if not proposal or proposal.initiating_user_id != member.user_id or proposal.agent_identity != agent_identity:
        fail("Proposal not found", 404)
    if proposal.status == "withdrawn":
        return {"id": proposal.id, "status": proposal.status, "version": proposal.version, "reference": f"Proposal #{proposal.reference_number}"}
    if proposal.status != "pending":
        fail("Only pending proposals can be withdrawn", 409)
    if proposal.version != expected_version:
        fail("Proposal changed; read its current version before withdrawing", 409)
    proposal.status = "withdrawn"
    db.flush()
    audit(db, identity, "proposal.withdrawn", proposal.id, {}, principal=identity)
    return {"id": proposal.id, "status": proposal.status, "version": proposal.version, "reference": f"Proposal #{proposal.reference_number}"}


def workload(db, week_start: date):
    # Estimates are spread evenly over weekdays in a task's explicit date range.
    week_end = week_start + timedelta(days=6)
    tasks = [r for r in leaf_tasks(active_tasks(db)) if r.data["status"] != "done"]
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

    target = db.get(Record, op["data"]["record_id"])
    if target is not None and target.deleted_at:
        return None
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
    for operation in p.operations:
        if operation["kind"].startswith("github_"):
            from .github_service import repository
            from .github_client import ProviderError

            try:
                repository(db, operation["data"]["repository_link_id"], identity)
            except (HTTPException, ProviderError):
                return False
    if member.role == "owner":
        return True
    if p.initiating_user_id != member.user_id:
        return False
    for op in p.operations:
        try:
            if op["kind"].startswith("github_"):
                continue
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

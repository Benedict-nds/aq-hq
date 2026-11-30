"""One policy for REST, MCP, comments and approval execution. No email-based OAuth linking."""

from fastapi import HTTPException
from sqlalchemy import select
from .models import Membership, ProjectAccess, User, OAuthIdentity, Record


class Principal(str):
    def __new__(cls, email, user_id, agent=False, identity_id=None, epoch=None):
        value = super().__new__(cls, "agent" if agent else email)
        value.user_id, value.agent, value.identity_id, value.epoch = (
            user_id,
            agent,
            identity_id,
            epoch,
        )
        value.email = email
        return value


def membership(db, identity):
    if isinstance(identity, Principal):
        user = db.get(User, identity.user_id)
    elif identity == "agent":
        from .config import settings

        user = db.scalar(
            select(User).where(User.email == settings().owner_email.strip().lower())
        )
    else:
        user = db.scalar(select(User).where(User.email == identity))
    member = (
        db.scalar(
            select(Membership)
            .where(
                Membership.user_id == user.id, Membership.workspace_id == "workspace"
            )
            .execution_options(populate_existing=True)
        )
        if user
        else None
    )
    if not member or member.status != "active":
        raise HTTPException(403, "Active workspace membership required")
    if is_agent(identity):
        if not member.agent_enabled or (
            getattr(identity, "epoch", None) is not None
            and identity.epoch != member.agent_epoch
        ):
            raise HTTPException(403, "Personal agent access is disabled or revoked")
        identity_id = getattr(identity, "identity_id", None)
        if identity_id and identity_id != "legacy-local-agent":
            linked = db.get(OAuthIdentity, identity_id, populate_existing=True)
            if not linked or not linked.enabled or linked.user_id != user.id:
                raise HTTPException(403, "OAuth identity is disabled")
    return member


def is_agent(identity):
    return getattr(identity, "agent", identity == "agent")


def principal_for(db, user_id, agent=False, identity_id=None):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(403, "Account unavailable")
    identity = Principal(user.email, user.id, agent, identity_id)
    member = membership(db, identity)
    identity.epoch = member.agent_epoch if agent else None
    return identity


def require_owner(db, identity):
    if is_agent(identity) or membership(db, identity).role != "owner":
        raise HTTPException(403, "Workspace owner approval or administration required")


def project_ids(db, member):
    return set(
        db.scalars(
            select(ProjectAccess.project_id).where(
                ProjectAccess.membership_id == member.id
            )
        )
    )


def can_read(db, record, identity):
    member = membership(db, identity)
    if record.deleted_at:
        return False
    if member.role == "owner":
        return True
    if record.kind in ("team", "costing"):
        return False
    project_id = (
        record.id if record.kind == "projects" else record.data.get("project_id")
    )
    if not project_id or project_id not in project_ids(db, member):
        return False
    if record.kind != "projects":
        project = db.get(Record, project_id)
        if not project or project.kind != "projects":
            return False
    # Return no relationship IDs that point out of the granted project.
    if record.kind == "tasks":
        for dep in [
            *record.data.get("dependencies", []),
            *(
                [record.data["parent_task_id"]]
                if record.data.get("parent_task_id")
                else []
            ),
        ]:
            linked = db.get(Record, dep)
            if (
                not linked
                or linked.kind != "tasks"
                or linked.data.get("project_id") != project_id
            ):
                return False
        milestone_id = record.data.get("milestone_id")
        if milestone_id:
            linked = db.get(Record, milestone_id)
            if (
                not linked
                or linked.kind != "milestones"
                or linked.data.get("project_id") != project_id
            ):
                return False
    return True


def read(db, kind, record_id, identity):
    from .services import get_record

    record = get_record(db, kind, record_id)
    if not can_read(db, record, identity):
        raise HTTPException(404, "Record not found")
    return record


TASK_FIELDS = {
    "status",
    "description",
    "estimate_hours",
    "start_date",
    "due_date",
    "acceptance_criteria",
}


def operation(db, op, identity):
    member = membership(db, identity)
    if op.kind == "comments":
        read(db, op.data["record_kind"], op.data["record_id"], identity)
        if member.role == "viewer":
            raise HTTPException(403, "Viewers cannot change comments")
        return
    before = read(db, op.kind, op.record_id, identity) if op.record_id else None
    if member.role == "owner":
        return
    if member.role != "member" or op.kind != "tasks" or op.action != "update":
        raise HTTPException(403, "This role cannot make that change")
    if before and any(
        value != before.data.get(key)
        for key, value in op.data.items()
        if key not in TASK_FIELDS
    ):
        raise HTTPException(
            403,
            "Members may only update task progress, description, estimates, dates and acceptance criteria",
        )
    read(db, "projects", op.data["project_id"], identity)


def summary(db, identity):
    member = membership(db, identity)
    return {
        "identity": getattr(identity, "email", str(identity)),
        "user_id": member.user_id,
        "role": member.role,
        "is_agent": is_agent(identity),
        "project_ids": sorted(project_ids(db, member)),
        "agent_enabled": member.agent_enabled,
    }

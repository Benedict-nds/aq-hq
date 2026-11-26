"""Owner-controlled invitations and explicit identity/membership lifecycle."""

from hashlib import sha256
from secrets import token_urlsafe
from time import time
from fastapi import HTTPException
from sqlalchemy import select, delete, func
from .models import (
    User,
    Workspace,
    Membership,
    ProjectAccess,
    Invitation,
    OAuthIdentity,
    CapacityLink,
    OwnerSession,
    now,
)
from .db import lock_workspace
from . import access


def digest(token):
    return sha256(token.encode()).hexdigest()


def bootstrap_owner(db, user):
    if not db.get(Workspace, "workspace"):
        from .config import settings

        db.add(Workspace(id="workspace", name=settings().workspace_name))
        db.flush()
    member = db.scalar(select(Membership).where(Membership.user_id == user.id))
    if not member:
        user.email_verified = True
        user.local_password_enabled = True
        member = Membership(user_id=user.id, role="owner", status="active")
        db.add(member)
        db.flush()
    return member


def projects(db, ids):
    from .services import get_record

    for project_id in set(ids):
        get_record(db, "projects", project_id)


def invite(db, identity, email, role, project_ids, expires_hours=48):
    from .services import audit

    lock_workspace(db)
    access.require_owner(db, identity)
    projects(db, project_ids)
    token = token_urlsafe(32)
    invitation = Invitation(
        token_hash=digest(token),
        email=email.strip().lower(),
        role=role,
        project_ids=sorted(set(project_ids)),
        expires_at=int(time()) + expires_hours * 3600,
        created_by=access.membership(db, identity).user_id,
    )
    db.add(invitation)
    db.flush()
    audit(
        db,
        identity,
        "invitation.created",
        invitation.id,
        {
            "email": invitation.email,
            "role": role,
            "project_ids": invitation.project_ids,
        },
    )
    return invitation, token


def accept(db, claims, invitation_hash=None):
    """Only called AFTER cryptographic OIDC validation. Claims never come from REST JSON."""
    from .services import audit

    lock_workspace(db)
    if claims.get("email_verified") is not True or not isinstance(
        claims.get("email"), str
    ):
        raise HTTPException(403, "A verified identity is required")
    linked = db.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.issuer == claims["iss"],
            OAuthIdentity.subject == claims["sub"],
        )
    )
    email = claims["email"].strip().lower()
    if invitation_hash:
        invitation = db.scalar(
            select(Invitation)
            .where(Invitation.token_hash == invitation_hash)
            .with_for_update()
        )
        if (
            not invitation
            or invitation.accepted_by
            or invitation.cancelled_at
            or invitation.expires_at <= int(time())
        ):
            raise HTTPException(
                410, "Invitation expired, cancelled or already accepted"
            )
        if invitation.email != email:
            raise HTTPException(
                403, "Sign in with the verified identity invited to this workspace"
            )
        # Never silently attach a new subject to an existing email/account.
        user = (
            db.get(User, linked.user_id)
            if linked
            else db.scalar(select(User).where(User.email == email))
        )
        if user and not linked:
            raise HTTPException(
                409, "An existing account requires explicit owner identity linking"
            )
        if not user:
            from .security import passwords

            user = User(
                email=email,
                password_hash="",
                local_password_enabled=False,
                email_verified=True,
            )
            db.add(user)
            db.flush()
            linked = OAuthIdentity(
                issuer=claims["iss"], subject=claims["sub"], user_id=user.id
            )
            db.add(linked)
            db.flush()
        if not linked.enabled:
            raise HTTPException(403, "Identity is disabled")
        member = db.scalar(select(Membership).where(Membership.user_id == user.id))
        if member and member.status != "removed":
            raise HTTPException(
                409, "Account already has a membership; ask the owner to manage it"
            )
        if not member:
            member = Membership(user_id=user.id, role=invitation.role, status="active")
            db.add(member)
            db.flush()
        else:
            member.role, member.status = invitation.role, "active"
            member.agent_epoch += 1
        projects(db, invitation.project_ids)
        db.execute(
            delete(ProjectAccess).where(ProjectAccess.membership_id == member.id)
        )
        for pid in invitation.project_ids:
            db.add(ProjectAccess(membership_id=member.id, project_id=pid))
        invitation.accepted_by = user.id
        audit(
            db,
            user.email,
            "invitation.accepted",
            invitation.id,
            {"user_id": user.id, "issuer": linked.issuer, "subject": linked.subject},
        )
    else:
        if not linked or not linked.enabled:
            raise HTTPException(
                403, "This identity has not been invited or explicitly linked"
            )
        user = db.get(User, linked.user_id)
    identity = access.principal_for(db, user.id)
    return user, identity


def listing(db, identity):
    access.require_owner(db, identity)
    output = []
    for member in db.scalars(select(Membership).order_by(Membership.id)):
        user = db.get(User, member.user_id)
        link = db.scalar(select(CapacityLink).where(CapacityLink.user_id == user.id))
        output.append(
            {
                "id": member.id,
                "user_id": user.id,
                "email": user.email,
                "email_verified": user.email_verified,
                "role": member.role,
                "status": member.status,
                "version": member.version,
                "project_ids": sorted(access.project_ids(db, member)),
                "agent_enabled": member.agent_enabled,
                "capacity_record_id": link.record_id if link else None,
            }
        )
    return output


def update(db, identity, member_id, payload):
    from .services import audit

    lock_workspace(db)
    access.require_owner(db, identity)
    member = db.get(Membership, member_id)
    if not member:
        raise HTTPException(404, "Membership not found")
    if member.version != payload.expected_version:
        raise HTTPException(409, "Membership changed; refresh")
    if (
        member.role == "owner"
        and member.status == "active"
        and (payload.role != "owner" or payload.status != "active")
    ):
        count = db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.role == "owner", Membership.status == "active")
        )
        if count <= 1:
            raise HTTPException(
                409, "The last active owner cannot be demoted, suspended or removed"
            )
    projects(db, payload.project_ids)
    before = {
        "role": member.role,
        "status": member.status,
        "project_ids": sorted(access.project_ids(db, member)),
    }
    member.role, member.status = payload.role, payload.status
    member.agent_epoch += 1
    db.execute(delete(ProjectAccess).where(ProjectAccess.membership_id == member.id))
    for pid in set(payload.project_ids):
        db.add(ProjectAccess(membership_id=member.id, project_id=pid))
    if payload.status != "active":
        db.execute(delete(OwnerSession).where(OwnerSession.user_id == member.user_id))
    db.flush()
    audit(
        db,
        identity,
        "membership.updated",
        member.id,
        {
            "before": before,
            "after": payload.model_dump(mode="json"),
            "user_id": member.user_id,
        },
    )
    return {
        "id": member.id,
        "role": member.role,
        "status": member.status,
        "version": member.version,
    }

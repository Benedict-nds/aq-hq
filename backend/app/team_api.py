from time import time
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import Field, StringConstraints
from typing import Annotated, Literal
from sqlalchemy import select
from .db import get_db, lock_workspace
from .security import actor, owner, human
from .schemas import Strict
from .models import (
    Invitation,
    Membership,
    OAuthIdentity,
    CapacityLink,
    MentionNotification,
    Comment,
    now,
)
from . import access, members, comments, services
from .config import settings

router = APIRouter()


class InviteInput(Strict):
    send_email: bool = False
    request_key: (
        Annotated[str, StringConstraints(min_length=1, max_length=100)] | None
    ) = None
    email: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=3,
            max_length=254,
            pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$",
        ),
    ]
    role: Literal["owner", "member", "viewer"] = "member"
    project_ids: list[str] = Field(default_factory=list, max_length=500)
    expires_hours: int = Field(default=48, ge=1, le=168)


class MemberInput(Strict):
    role: Literal["owner", "member", "viewer"]
    status: Literal["active", "suspended", "removed"]
    project_ids: list[str] = Field(default_factory=list, max_length=500)
    expected_version: int = Field(ge=1)


class LinkInput(Strict):
    user_id: str
    issuer: str
    subject: Annotated[
        str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\s\x00]+$")
    ]


class CapacityInput(Strict):
    user_id: str | None = None


class AgentInput(Strict):
    enabled: bool


@router.get("/api/members")
def member_list(identity=Depends(owner), db=Depends(get_db)):
    return members.listing(db, identity)


@router.put("/api/members/{member_id}")
def member_update(
    member_id: str, payload: MemberInput, identity=Depends(owner), db=Depends(get_db)
):
    result = members.update(db, identity, member_id, payload)
    db.commit()
    return result


@router.post("/api/invitations", status_code=201)
def invitation_create(
    payload: InviteInput,
    tasks: BackgroundTasks,
    identity=Depends(owner),
    db=Depends(get_db),
):
    from . import mail
    from .models import InvitationRequest, EmailDispatch
    from hashlib import sha256
    import json

    lock_workspace(db)
    access.require_owner(db, identity)
    if payload.send_email and not payload.request_key:
        raise HTTPException(
            422, "Email invitations require a request_key for safe retries"
        )
    key = (
        sha256((identity.user_id + ":" + payload.request_key).encode()).hexdigest()
        if payload.request_key
        else None
    )
    values = payload.model_dump(exclude={"request_key"})
    values["email"] = values["email"].lower()
    values["project_ids"] = sorted(set(values["project_ids"]))
    fingerprint = sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    previous = db.get(InvitationRequest, key) if key else None
    if previous:
        if previous.fingerprint != fingerprint:
            raise HTTPException(
                409, "Request key already belongs to a different invitation"
            )
        invitation = db.get(Invitation, previous.invitation_id)
        dispatch = db.scalar(
            select(EmailDispatch).where(
                EmailDispatch.source_id == invitation.id,
                EmailDispatch.purpose == "invitation",
            )
        )
        return {
            "id": invitation.id,
            "expires_at": invitation.expires_at,
            "email_delivery": dispatch.state if dispatch else "pending",
            "invitation_link": None,
            "reused": True,
        }
    if payload.send_email and not mail.configured():
        raise HTTPException(
            503, "Email delivery is not configured. No invitation email was sent."
        )
    invitation, token = members.invite(
        db, identity, **{k: v for k, v in values.items() if k != "send_email"}
    )
    if key:
        db.add(
            InvitationRequest(
                key_hash=key, fingerprint=fingerprint, invitation_id=invitation.id
            )
        )
    db.commit()
    link = settings().public_app_url.rstrip("/") + "/#invite=" + quote(token)
    if payload.send_email:
        tasks.add_task(
            mail.deliver, invitation.id, invitation.email, link, "invitation"
        )
    return {
        "id": invitation.id,
        "expires_at": invitation.expires_at,
        "email_delivery": "requested" if payload.send_email else "not_sent",
        "invitation_link": link,
        "reused": False,
    }


@router.get("/api/invitations")
def invitation_list(identity=Depends(owner), db=Depends(get_db)):
    return [
        {
            "id": i.id,
            "email": i.email,
            "role": i.role,
            "expires_at": i.expires_at,
            "status": "cancelled"
            if i.cancelled_at
            else "accepted"
            if i.accepted_by
            else "expired"
            if i.expires_at <= int(time())
            else "pending",
        }
        for i in db.scalars(select(Invitation).order_by(Invitation.created_at.desc()))
    ]


@router.post("/api/invitations/{invitation_id}/cancel")
def invitation_cancel(invitation_id: str, identity=Depends(owner), db=Depends(get_db)):
    lock_workspace(db)
    access.require_owner(db, identity)
    invitation = db.get(Invitation, invitation_id)
    if not invitation:
        raise HTTPException(404, "Invitation not found")
    if invitation.accepted_by:
        raise HTTPException(409, "Invitation already accepted")
    invitation.cancelled_at = now()
    services.audit(db, identity, "invitation.cancelled", invitation.id, {})
    db.commit()
    return {"status": "cancelled"}


@router.get("/api/members/identity-link-context")
def identity_link_context(identity=Depends(owner), db=Depends(get_db)):
    """Owner's current authenticated account, not an email-based account lookup."""
    from .mcp.http import HttpSettings

    access.require_owner(db, identity)
    member = access.membership(db, identity)
    return {
        "user_id": member.user_id,
        "role": member.role,
        "workspace_id": member.workspace_id,
        "issuer": HttpSettings().oauth_issuer or None,
        "identities": [
            {
                "id": item.id,
                "issuer": item.issuer,
                "subject": item.subject,
                "enabled": item.enabled,
            }
            for item in db.scalars(
                select(OAuthIdentity).where(OAuthIdentity.user_id == member.user_id)
            )
        ],
    }


@router.post("/api/members/identity-link")
def identity_link(payload: LinkInput, identity=Depends(owner), db=Depends(get_db)):
    from .mcp.http import HttpSettings

    lock_workspace(db)
    access.require_owner(db, identity)
    if payload.issuer != HttpSettings().oauth_issuer:
        raise HTTPException(422, "Use the configured issuer exactly")
    member = db.scalar(
        select(Membership).where(
            Membership.user_id == payload.user_id, Membership.status == "active"
        )
    )
    if not member:
        raise HTTPException(404, "Active member not found")
    existing = db.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.issuer == payload.issuer,
            OAuthIdentity.subject == payload.subject,
        )
    )
    if existing and existing.user_id != payload.user_id:
        raise HTTPException(409, "Identity already belongs to another account")
    if not existing:
        existing = OAuthIdentity(
            user_id=payload.user_id, issuer=payload.issuer, subject=payload.subject
        )
        db.add(existing)
        db.flush()
    existing.enabled = True
    services.audit(
        db,
        identity,
        "identity.linked",
        existing.id,
        {
            "user_id": payload.user_id,
            "issuer": payload.issuer,
            "subject": payload.subject,
        },
    )
    db.commit()
    return {"id": existing.id, "user_id": existing.user_id}


@router.put("/api/capacity-links/{record_id}")
def capacity_link(
    record_id: str, payload: CapacityInput, identity=Depends(owner), db=Depends(get_db)
):
    lock_workspace(db)
    access.require_owner(db, identity)
    services.get_record(db, "team", record_id)
    old = db.get(CapacityLink, record_id)
    if old:
        db.delete(old)
        db.flush()
    if payload.user_id:
        member = db.scalar(
            select(Membership).where(
                Membership.user_id == payload.user_id, Membership.status == "active"
            )
        )
        if not member:
            raise HTTPException(404, "Active member not found")
        previous = db.scalar(
            select(CapacityLink).where(CapacityLink.user_id == payload.user_id)
        )
        if previous:
            db.delete(previous)
            db.flush()
        db.add(CapacityLink(record_id=record_id, user_id=payload.user_id))
    services.audit(
        db, identity, "capacity.linked", record_id, {"user_id": payload.user_id}
    )
    db.commit()
    return {"record_id": record_id, "user_id": payload.user_id}


@router.get("/api/records/{kind}/{record_id}/mention-candidates")
def mention_candidates(
    kind: str, record_id: str, identity=Depends(actor), db=Depends(get_db)
):
    return comments.eligible(db, kind, record_id, identity)


@router.get("/api/notifications")
def notifications(identity=Depends(human), db=Depends(get_db)):
    member = access.membership(db, identity)
    output = []
    for n in db.scalars(
        select(MentionNotification)
        .where(MentionNotification.user_id == member.user_id)
        .order_by(MentionNotification.created_at.desc())
        .limit(200)
    ):
        comment = db.get(Comment, n.comment_id)
        if not comment or comment.deleted_at:
            continue
        try:
            access.read(db, comment.record_kind, comment.record_id, identity)
        except HTTPException:
            continue
        output.append(
            {
                "id": n.id,
                "read": n.read_at is not None,
                "created_at": comments.stamp(n.created_at),
                "comment": comments.public(db, comment, identity),
            }
        )
    return output


@router.post("/api/notifications/{notification_id}/read")
def notification_read(
    notification_id: str, identity=Depends(human), db=Depends(get_db)
):
    member = access.membership(db, identity)
    n = db.get(MentionNotification, notification_id)
    if not n or n.user_id != member.user_id:
        raise HTTPException(404, "Notification not found")
    comment = db.get(Comment, n.comment_id)
    if not comment or comment.deleted_at:
        raise HTTPException(404, "Notification not found")
    access.read(db, comment.record_kind, comment.record_id, identity)
    n.read_at = now()
    db.commit()
    return {"read": True}


@router.post("/api/integration/agent-access")
def agent_access(payload: AgentInput, identity=Depends(human), db=Depends(get_db)):
    lock_workspace(db)
    member = access.membership(db, identity)
    member.agent_enabled = payload.enabled
    member.agent_epoch += 1
    services.audit(
        db, identity, "agent.access_changed", member.id, {"enabled": payload.enabled}
    )
    db.commit()
    return {"enabled": payload.enabled}


@router.post("/api/integration/revoke")
def revoke(identity=Depends(human), db=Depends(get_db)):
    lock_workspace(db)
    member = access.membership(db, identity)
    member.agent_enabled = False
    member.agent_epoch += 1
    # Disable exact mapped identities too. Owner can explicitly relink after review.
    for linked in db.scalars(
        select(OAuthIdentity).where(OAuthIdentity.user_id == member.user_id)
    ):
        linked.enabled = False
    services.audit(db, identity, "agent.authorization_revoked", member.id, {})
    db.commit()
    return {
        "enabled": False,
        "note": "AQ access is blocked. Remove the saved connection separately in ChatGPT; AQ cannot delete it or revoke Auth0 tokens held by ChatGPT.",
    }


@router.get("/api/auth/oauth/config")
def oauth_configuration():
    return {"ready": False, "retired": True}


@router.get("/api/auth/oauth/start")
@router.get("/api/auth/oauth/callback")
@router.post("/api/auth/oauth/session")
def retired_web_login():
    raise HTTPException(
        410,
        "AQ uses email and password sign-in. Auth0 remains available only for ChatGPT MCP authorization.",
    )

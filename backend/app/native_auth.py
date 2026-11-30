"""Email ownership is proved by one-use mail tokens, never invitation possession alone."""

from time import time
from secrets import token_urlsafe
from typing import Annotated
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Request, BackgroundTasks
from pydantic import StringConstraints
from sqlalchemy import select, update, delete, or_
from . import access, members, mail, services
from .config import settings
from .db import get_db, lock_workspace
from .models import (
    User,
    Membership,
    Invitation,
    EmailToken,
    EmailDeliveryStatus,
    OwnerSession,
    ProjectAccess,
    now,
)
from .schemas import Strict
from .password_policy import Password
from .security import (
    owner,
    human,
    actor,
    bearer,
    passwords,
    password_verification_slots,
    throttle_action,
)

router = APIRouter()
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=3,
        max_length=254,
        pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$",
    ),
]
Token = Annotated[str, StringConstraints(min_length=20, max_length=200)]


class EmailInput(Strict):
    email: Email


class EnrollmentInput(EmailInput):
    invitation_token: Token


class TokenInput(Strict):
    token: Token


class PasswordInput(TokenInput):
    password: Password
    password_confirmation: Password


class PasswordChangeInput(Strict):
    current_password: Annotated[str, StringConstraints(max_length=1024)]
    new_password: Password
    password_confirmation: Password


@router.post("/api/auth/password/change")
def change_password(
    payload: PasswordChangeInput,
    request: Request,
    identity=Depends(human),
    credentials=Depends(bearer),
    db=Depends(get_db),
):
    throttle_action(db, host(request), "password-change", identity.user_id, 10, 5)
    if payload.new_password != payload.password_confirmation:
        raise HTTPException(422, "Passwords do not match.")
    lock_workspace(db)
    # Recheck the session after acquiring the shared lock: a concurrent reset or
    # password change may have revoked it while this request was waiting.
    db.expire_all()
    current = actor(credentials, db)
    access.membership(db, current)
    user = db.scalar(select(User).where(User.id == current.user_id).with_for_update())
    with password_verification_slots:
        if (
            not user.local_password_enabled
            or not user.password_hash
            or not passwords.verify(payload.current_password, user.password_hash)
        ):
            raise HTTPException(
                400,
                "Current password is incorrect. If you have not established a native password, use Forgot password.",
            )
        user.password_hash = passwords.hash(payload.new_password)
    db.execute(delete(OwnerSession).where(OwnerSession.user_id == user.id))
    db.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user.id, EmailToken.used_at.is_(None))
        .values(used_at=now())
    )
    services.audit(
        db, current, "account.password_changed", user.id, {"sessions_revoked": True}
    )
    db.commit()
    return {
        "message": "Your password has been changed. Sign in again with your new password."
    }


def host(request):
    return request.client.host if request.client else "unknown"


def active_member(db, user):
    return (
        db.scalar(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.workspace_id == "workspace",
                Membership.status == "active",
            )
        )
        if user
        else None
    )


def invitation(db, invitation_id=None, token_hash=None):
    query = (
        select(Invitation).where(Invitation.id == invitation_id)
        if invitation_id
        else select(Invitation).where(Invitation.token_hash == token_hash)
    )
    row = db.scalar(query.with_for_update())
    if not row or row.accepted_by or row.cancelled_at or row.expires_at <= int(time()):
        raise HTTPException(
            410,
            "Invitation is invalid, expired, cancelled or already accepted. Ask the owner for a new invitation.",
        )
    return row


def mint(db, purpose, email, user_id=None, invitation_id=None):
    raw = token_urlsafe(32)
    row = EmailToken(
        token_hash=members.digest(raw),
        purpose=purpose,
        email=email,
        user_id=user_id,
        invitation_id=invitation_id,
        expires_at=int(time()) + settings().password_link_minutes * 60,
    )
    db.add(row)
    db.flush()
    db.commit()
    # Configured origin only; tokens in fragments are not sent on page GETs.
    link = (
        settings().public_app_url.rstrip("/")
        + "/#"
        + ("enroll" if purpose == "enrollment" else "reset")
        + "="
        + quote(raw)
    )
    return row.id, raw, link


@router.post("/api/auth/enrollment/request", status_code=202)
def request_enrollment(
    payload: EnrollmentInput,
    request: Request,
    tasks: BackgroundTasks,
    db=Depends(get_db),
):
    email = payload.email.lower()
    throttle_action(db, host(request), "enrollment", email, 5, 3)
    lock_workspace(db)
    invite = invitation(db, token_hash=members.digest(payload.invitation_token))
    if invite.email != email:
        raise HTTPException(400, "Use the email address on your invitation.")
    user = db.scalar(select(User).where(User.email == email))
    member = (
        db.scalar(select(Membership).where(Membership.user_id == user.id))
        if user
        else None
    )
    if member:
        if member.status != "active":
            raise HTTPException(
                403,
                "Ask the owner to restore your membership before setting a password.",
            )
        raise HTTPException(
            409,
            "This account already has workspace access. Use Forgot password to establish or reset your personal password.",
        )
    if not mail.configured():
        raise HTTPException(
            503,
            "Email verification is unavailable. No verification email was sent. Ask the workspace owner to configure email delivery.",
        )
    token_id, _, link = mint(
        db, "enrollment", email, user.id if user else None, invite.id
    )
    tasks.add_task(mail.deliver, token_id, email, link, "enrollment")
    return {
        "message": "Verification requested. If delivery succeeds, use the link in your invited email to set your password. Contact the owner if it does not arrive."
    }


@router.post("/api/auth/password/forgot", status_code=202)
def forgot(
    payload: EmailInput, request: Request, tasks: BackgroundTasks, db=Depends(get_db)
):
    email = payload.email.lower()
    throttle_action(db, host(request), "password-request", email, 5, 3)
    available = mail.configured()
    if available:
        lock_workspace(db)
        user = db.scalar(select(User).where(User.email == email))
        if active_member(db, user):
            token_id, _, link = mint(db, "reset", email, user.id)
            tasks.add_task(mail.deliver, token_id, email, link, "reset")
    return {
        "message": (
            "If an eligible account exists and delivery succeeds, a password link will arrive shortly. Check your inbox, or contact the workspace owner if it does not arrive."
            if available
            else "Email recovery is currently unavailable. No recovery email was sent. Contact the workspace owner."
        ),
        "delivery_available": available,
    }


def check(db, raw):
    row = db.scalar(
        select(EmailToken)
        .where(EmailToken.token_hash == members.digest(raw))
        .with_for_update()
    )
    if not row or row.used_at or row.expires_at <= int(time()):
        raise HTTPException(
            410, "This link is invalid, expired or already used. Request a new link."
        )
    user = db.get(User, row.user_id) if row.user_id else None
    if row.user_id and (not user or user.email != row.email):
        raise HTTPException(410, "This link is no longer valid. Request a new link.")
    if row.purpose == "reset":
        if not active_member(db, user):
            raise HTTPException(
                410, "This link is no longer available. Contact the workspace owner."
            )
    else:
        invite = invitation(db, invitation_id=row.invitation_id)
        if invite.email != row.email:
            raise HTTPException(
                410, "This link is no longer valid. Request a new link."
            )
        # A parallel enrollment or existing membership must not be overwritten.
        other = db.scalar(select(User).where(User.email == row.email))
        if other and other.id != row.user_id:
            raise HTTPException(
                410, "An account now exists. Use Forgot password instead."
            )
        if user and db.scalar(select(Membership).where(Membership.user_id == user.id)):
            raise HTTPException(
                410, "An account now has workspace access. Use Forgot password instead."
            )
    return row, user


@router.post("/api/auth/password/check")
def validate_token(payload: TokenInput, request: Request, db=Depends(get_db)):
    throttle_action(
        db, host(request), "password-check", members.digest(payload.token), 30, 10
    )
    row, _ = check(db, payload.token)
    return {"valid": True, "purpose": row.purpose}


@router.post("/api/auth/password/set")
def set_password(payload: PasswordInput, request: Request, db=Depends(get_db)):
    throttle_action(
        db, host(request), "password-set", members.digest(payload.token), 10, 5
    )
    if payload.password != payload.password_confirmation:
        raise HTTPException(422, "Passwords do not match.")
    lock_workspace(db)
    row, user = check(db, payload.token)
    with password_verification_slots:
        hashed = passwords.hash(payload.password)
    if user is None:
        user = User(
            email=row.email,
            password_hash=hashed,
            email_verified=True,
            local_password_enabled=True,
        )
        db.add(user)
        db.flush()
    else:
        user.password_hash = hashed
        user.email_verified = True
        user.local_password_enabled = True
    if row.purpose == "enrollment":
        invite = invitation(db, invitation_id=row.invitation_id)
        members.projects(db, invite.project_ids)
        member = Membership(user_id=user.id, role=invite.role, status="active")
        db.add(member)
        db.flush()
        for pid in set(invite.project_ids):
            db.add(ProjectAccess(membership_id=member.id, project_id=pid))
        invite.accepted_by = user.id
        services.audit(
            db,
            access.Principal(user.email, user.id),
            "invitation.accepted",
            invite.id,
            {"user_id": user.id, "verification": "email-link"},
        )
    # Conditional consume + workspace lock gives a single winner on both databases.
    claimed = db.execute(
        update(EmailToken)
        .where(
            EmailToken.id == row.id,
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > int(time()),
        )
        .values(used_at=now())
    )
    if claimed.rowcount != 1:
        raise HTTPException(410, "This link has already been used. Request a new link.")
    condition = EmailToken.user_id == user.id
    if row.invitation_id:
        condition = or_(condition, EmailToken.invitation_id == row.invitation_id)
    db.execute(
        update(EmailToken)
        .where(condition, EmailToken.used_at.is_(None))
        .values(used_at=now())
    )
    db.execute(delete(OwnerSession).where(OwnerSession.user_id == user.id))
    services.audit(
        db,
        access.Principal(user.email, user.id),
        "account.enrolled" if row.purpose == "enrollment" else "account.password_reset",
        user.id,
        {"sessions_revoked": True, "email_verified": True},
    )
    db.commit()
    return {
        "message": "Your password has been saved. Sign in with your own email and new password."
    }


@router.get("/api/workspace/email-status")
def email_status(identity=Depends(owner), db=Depends(get_db)):
    from .comments import stamp

    state = db.get(EmailDeliveryStatus, "email")
    return {
        "configured": mail.configured(),
        "provider": settings().mail_provider,
        "last_provider_accepted_at": stamp(state.last_accepted_at) if state else None,
        "last_attempt_at": stamp(state.last_attempt_at) if state else None,
        "last_smtp_accepted_at": stamp(state.last_accepted_at) if state else None,
        "last_failure_at": stamp(state.last_failure_at) if state else None,
        "failure_code": state.failure_code if state else None,
        "note": "Provider acceptance does not prove inbox delivery. No delivery credentials, recipients or links are exposed.",
    }

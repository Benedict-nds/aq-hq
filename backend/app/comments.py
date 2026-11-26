"""Authenticated, plain-text threads. Agent mutations execute only inside approval."""

from datetime import timezone

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from . import access
from .db import lock_workspace
from .models import Comment, User, now
from .schemas import CommentProposalCreate, CommentProposalEdit, CommentTarget


def target(db, kind, record_id, identity):
    member = access.membership(db, identity)
    if kind not in ("projects", "tasks"):
        raise HTTPException(404, "Comment target not found")
    access.read(db, kind, record_id, identity)
    return db.get(User, member.user_id)


def find(db, kind, record_id, comment_id, identity):
    target(db, kind, record_id, identity)
    comment = db.get(Comment, comment_id)
    if not comment or (comment.record_kind, comment.record_id) != (kind, record_id):
        raise HTTPException(404, "Comment not found")
    return comment


def stamp(value):
    return (
        value.replace(tzinfo=value.tzinfo or timezone.utc).isoformat()
        if value
        else None
    )


def public(db, comment, identity):
    user = db.get(User, comment.author_user_id) if comment.author_user_id else None
    member = access.membership(db, identity)
    own = (
        access.is_agent(identity)
        and comment.author_type == "agent"
        and comment.initiating_user_id == member.user_id
    ) or (
        not access.is_agent(identity)
        and comment.author_type != "agent"
        and comment.author_user_id == member.user_id
    )
    initiator = (
        db.get(User, comment.initiating_user_id) if comment.initiating_user_id else None
    )
    return {
        "id": comment.id,
        "record_kind": comment.record_kind,
        "record_id": comment.record_id,
        "parent_id": comment.parent_id,
        "author": "AQ Agent" if comment.author_type == "agent" else user.email,
        "content": "" if comment.deleted_at else comment.content,
        "mentions": [] if comment.deleted_at else comment.mentions,
        "initiating_member": initiator.email
        if initiator and comment.author_type == "agent"
        else None,
        "version": comment.version,
        "created_at": stamp(comment.created_at),
        "edited_at": stamp(comment.edited_at),
        "deleted_at": stamp(comment.deleted_at),
        "can_edit": own
        and not comment.deleted_at
        and not access.is_agent(identity)
        and member.role != "viewer",
        "can_delete": own
        and not comment.deleted_at
        and not access.is_agent(identity)
        and member.role != "viewer",
    }


def validate(db, op, identity):
    model = {
        "create": CommentProposalCreate,
        "update": CommentProposalEdit,
        "delete": CommentTarget,
    }[op.action]
    data = model.model_validate(op.data).model_dump()
    user = target(db, data["record_kind"], data["record_id"], identity)
    access.operation(db, op, identity)
    validate_mentions(db, data, identity)
    comment = None
    if op.action == "create" and data["parent_id"]:
        parent = find(
            db, data["record_kind"], data["record_id"], data["parent_id"], identity
        )
        if parent.parent_id:
            raise HTTPException(422, "Replies may only reference a root comment")
    if op.action != "create":
        comment = find(
            db, data["record_kind"], data["record_id"], op.record_id, identity
        )
        if not (
            (
                access.is_agent(identity)
                and comment.author_type == "agent"
                and comment.initiating_user_id == user.id
            )
            or (
                not access.is_agent(identity)
                and comment.author_type != "agent"
                and comment.author_user_id == user.id
            )
        ):
            raise HTTPException(403, "You may only change your own comments")
        if comment.version != op.expected_version:
            raise HTTPException(
                409, "Comment changed. Refresh and review its current version."
            )
        if comment.deleted_at:
            raise HTTPException(409, "Comment has been deleted")
    return data, user, comment


def mutate(db, op, identity, audit_actor):
    from .services import audit

    lock_workspace(db)
    data, user, comment = validate(db, op, identity)
    before = public(db, comment, identity) if comment else None
    if op.action == "create":
        comment = Comment(
            **data,
            author_type="agent" if access.is_agent(identity) else "owner",
            author_user_id=None if access.is_agent(identity) else user.id,
            initiating_user_id=user.id,
        )
        db.add(comment)
    elif op.action == "update":
        comment.content = data["content"]
        comment.mentions = data.get("mentions", [])
        comment.edited_at = now()
        comment.updated_at = now()
    else:
        comment.content = ""
        comment.mentions = []
        comment.deleted_at = now()
        comment.updated_at = now()
    db.flush()
    sync_mentions(db, comment, user.id)
    result = public(db, comment, identity)
    audit(
        db,
        identity,
        "comment." + op.action,
        comment.id,
        {
            "before": before,
            "after": result,
            "approved_by": str(audit_actor)
            if str(audit_actor) != str(identity)
            else None,
        },
    )
    return result


def page(db, kind, record_id, identity, limit=20, cursor=None, parent_id=None):
    target(db, kind, record_id, identity)
    if parent_id:
        parent = find(db, kind, record_id, parent_id, identity)
        if parent.parent_id:
            raise HTTPException(422, "Expected a root comment")
    query = select(Comment).where(
        Comment.record_kind == kind,
        Comment.record_id == record_id,
        Comment.parent_id == parent_id,
    )
    if cursor:
        boundary = find(db, kind, record_id, cursor, identity)
        if boundary.parent_id != parent_id:
            raise HTTPException(422, "Cursor belongs to another thread")
        query = query.where(
            or_(
                Comment.created_at < boundary.created_at,
                and_(
                    Comment.created_at == boundary.created_at, Comment.id < boundary.id
                ),
            )
        )
    rows = list(
        db.scalars(
            query.order_by(Comment.created_at.desc(), Comment.id.desc()).limit(
                limit + 1
            )
        )
    )
    items = []
    for comment in rows[:limit]:
        item = public(db, comment, identity)
        if parent_id is None:
            item["replies"] = page(
                db, kind, record_id, identity, 3, parent_id=comment.id
            )
            item["reply_count"] = db.scalar(
                select(func.count())
                .select_from(Comment)
                .where(Comment.parent_id == comment.id)
            )
        items.append(item)
    return {
        "items": items,
        "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
    }


def eligible(db, kind, record_id, identity):
    from .models import Membership

    target(db, kind, record_id, identity)
    users = []
    for member in db.scalars(select(Membership).where(Membership.status == "active")):
        candidate = access.principal_for(db, member.user_id)
        try:
            access.read(db, kind, record_id, candidate)
        except HTTPException:
            continue
        user = db.get(User, member.user_id)
        users.append({"id": user.id, "email": user.email})
    return users


def validate_mentions(db, data, identity):
    if "content" not in data:
        return
    allowed = {
        u["id"]: u["email"]
        for u in eligible(db, data["record_kind"], data["record_id"], identity)
    }
    for user_id in data.get("mentions", []):
        if user_id not in allowed or "@" + allowed[user_id] not in data["content"]:
            raise HTTPException(
                422,
                "Mention requires an active member with project access and their @email in the content",
            )


def sync_mentions(db, comment, author_id):
    from .models import MentionNotification
    from sqlalchemy import delete

    desired = set(comment.mentions) - {author_id} if not comment.deleted_at else set()
    existing = list(
        db.scalars(
            select(MentionNotification).where(
                MentionNotification.comment_id == comment.id
            )
        )
    )
    for notification in existing:
        if notification.user_id not in desired:
            db.delete(notification)
    current = {n.user_id for n in existing}
    for user_id in desired - current:
        db.add(MentionNotification(user_id=user_id, comment_id=comment.id))

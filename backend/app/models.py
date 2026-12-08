from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Boolean,
    UniqueConstraint,
    Integer,
    String,
    Text,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now():
    return datetime.now(timezone.utc)


def uid():
    return str(uuid4())


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    local_password_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ReferenceNumber(Base):
    __tablename__ = "reference_numbers"
    __table_args__ = {"sqlite_autoincrement": True}
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)


class Record(Base):
    __tablename__ = "records"
    reference_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    __table_args__ = (CheckConstraint("version > 0", name="ck_records_version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(30), index=True)
    data: Mapped[dict] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __mapper_args__ = {"version_id_col": version}


class Proposal(Base):
    __tablename__ = "proposals"
    reference_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_proposals_version"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')", name="ck_proposals_status"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    initiating_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    agent_identity: Mapped[str | None] = mapped_column(String(180), nullable=True)
    request_key: Mapped[str] = mapped_column(String(100), unique=True)
    explanation: Mapped[str] = mapped_column(Text)
    operations: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    result: Mapped[list | None] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __mapper_args__ = {"version_id_col": version}


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(80))
    record_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OwnerSession(Base):
    __tablename__ = "owner_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False, index=True)


class LoginBucket(Base):
    __tablename__ = "login_buckets"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)


class IntegrationEvidence(Base):
    __tablename__ = "integration_evidence"
    # Hash of the server-side OAuth binding; never a credential or token.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_authenticated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __mapper_args__ = {"version_id_col": version}


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = (
        Index(
            "ix_comments_thread_page",
            "record_kind",
            "record_id",
            "parent_id",
            "created_at",
            "id",
        ),
        CheckConstraint("version > 0", name="ck_comments_version"),
        CheckConstraint(
            "record_kind IN ('projects', 'tasks')", name="ck_comments_kind"
        ),
        CheckConstraint(
            "(author_type = 'owner' AND author_user_id IS NOT NULL) OR (author_type = 'agent' AND author_user_id IS NULL)",
            name="ck_comments_author",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    record_id: Mapped[str] = mapped_column(ForeignKey("records.id"), index=True)
    record_kind: Mapped[str] = mapped_column(String(30))
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("comments.id"), nullable=True, index=True
    )
    author_type: Mapped[str] = mapped_column(String(10))
    author_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    initiating_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    mentions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    content: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    __mapper_args__ = {"version_id_col": version}


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="workspace")
    name: Mapped[str] = mapped_column(String(120))


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_membership_user"),
        CheckConstraint(
            "role IN ('owner','member','viewer')", name="ck_membership_role"
        ),
        CheckConstraint(
            "status IN ('active','suspended','removed')", name="ck_membership_status"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id"), default="workspace"
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), default="active")
    agent_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    agent_epoch: Mapped[int] = mapped_column(Integer, default=1)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    __mapper_args__ = {"version_id_col": version}


class ProjectAccess(Base):
    __tablename__ = "project_access"
    membership_id: Mapped[str] = mapped_column(
        ForeignKey("memberships.id"), primary_key=True
    )
    project_id: Mapped[str] = mapped_column(ForeignKey("records.id"), primary_key=True)


class OAuthIdentity(Base):
    __tablename__ = "oauth_identities"
    __table_args__ = (UniqueConstraint("issuer", "subject", name="uq_oauth_identity"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    issuer: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Invitation(Base):
    __tablename__ = "invitations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(10))
    project_ids: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    accepted_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OAuthLogin(Base):
    __tablename__ = "oauth_logins"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    verifier: Mapped[str] = mapped_column(String(128))
    nonce: Mapped[str] = mapped_column(String(128))
    invitation_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[int] = mapped_column(Integer, index=True)


class CapacityLink(Base):
    __tablename__ = "capacity_links"
    record_id: Mapped[str] = mapped_column(ForeignKey("records.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)


class MentionNotification(Base):
    __tablename__ = "mention_notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "comment_id", name="uq_mention_notification"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    comment_id: Mapped[str] = mapped_column(ForeignKey("comments.id"), index=True)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmailToken(Base):
    __tablename__ = "email_tokens"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('enrollment','reset')", name="ck_email_token_purpose"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(12))
    email: Mapped[str] = mapped_column(String(254))
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    invitation_id: Mapped[str | None] = mapped_column(
        ForeignKey("invitations.id"), nullable=True, index=True
    )
    expires_at: Mapped[int] = mapped_column(Integer, index=True)
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmailDeliveryStatus(Base):
    __tablename__ = "email_delivery_status"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default="email")
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_failure_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True)


class EmailDispatch(Base):
    __tablename__ = "email_dispatches"
    __table_args__ = (
        UniqueConstraint("purpose", "source_id", name="uq_email_dispatch_source"),
        CheckConstraint(
            "state IN ('sending','accepted','failed','uncertain','skipped')",
            name="ck_email_dispatch_state",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    source_id: Mapped[str] = mapped_column(String(36))
    purpose: Mapped[str] = mapped_column(String(12))
    provider: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(12))
    failure_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(254), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EmailSendBudget(Base):
    __tablename__ = "email_send_budgets"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    reserved: Mapped[int] = mapped_column(Integer, default=0)


class InvitationRequest(Base):
    __tablename__ = "invitation_requests"
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    invitation_id: Mapped[str] = mapped_column(ForeignKey("invitations.id"))


class GitHubIdentity(Base):
    __tablename__ = "github_identities"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    github_id: Mapped[str] = mapped_column(String(40), unique=True)
    login: Mapped[str] = mapped_column(String(100))
    token: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(Integer)


class GitHubFlow(Base):
    __tablename__ = "github_flows"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    session_id: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class GitHubRepository(Base):
    __tablename__ = "github_repositories"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "repository_id", name="uq_github_project_repository"
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    project_id: Mapped[str] = mapped_column(ForeignKey("records.id"), index=True)
    installation_id: Mapped[str] = mapped_column(String(40))
    repository_id: Mapped[str] = mapped_column(String(40), index=True)
    full_name: Mapped[str] = mapped_column(String(250))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    cache: Mapped[dict] = mapped_column(JSON, default=dict)
    sync_due: Mapped[int] = mapped_column(Integer, default=0)
    dirty_version: Mapped[int] = mapped_column(Integer, default=1)
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(80), nullable=True)


class GitHubDelivery(Base):
    __tablename__ = "github_deliveries"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    event: Mapped[str] = mapped_column(String(60))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class GitHubTaskLink(Base):
    __tablename__ = "github_task_links"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "repository_link_id",
            "kind",
            "number",
            name="uq_github_task_target",
        ),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(ForeignKey("records.id"), index=True)
    repository_link_id: Mapped[str] = mapped_column(
        ForeignKey("github_repositories.id")
    )
    kind: Mapped[str] = mapped_column(String(10))
    number: Mapped[int] = mapped_column(Integer)


class GitHubCommand(Base):
    __tablename__ = "github_commands"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    request_key: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    agent_identity: Mapped[str | None] = mapped_column(String(180), nullable=True)
    repository_link_id: Mapped[str] = mapped_column(
        ForeignKey("github_repositories.id")
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("records.id"))
    payload: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    retry_at: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class GitHubNotice(Base):
    __tablename__ = "github_notices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    repository_link_id: Mapped[str] = mapped_column(
        ForeignKey("github_repositories.id")
    )
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


@event.listens_for(Record, "before_insert")
@event.listens_for(Proposal, "before_insert")
def allocate_reference(mapper, connection, target):
    # Database-generated numbers are safe across concurrent processes. Never accept
    # a user-provided display number; UUIDs remain the canonical identities.
    target.reference_number = connection.execute(
        ReferenceNumber.__table__.insert().values()
    ).inserted_primary_key[0]

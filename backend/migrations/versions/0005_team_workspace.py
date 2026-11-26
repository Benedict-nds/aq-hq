"""Shared accounts, explicit project grants, identity mappings and notifications.

Additive upgrade. Downgrade must not be used after inviting members without backup.
"""

from alembic import op
import sqlalchemy as sa
from uuid import uuid4

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # Use the immutable table definitions for this revision, not application startup.
    op.add_column(
        "users",
        sa.Column(
            "email_verified", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.create_table(
        "workspaces",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
    )
    op.create_table(
        "memberships",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("agent_enabled", sa.Boolean(), nullable=False),
        sa.Column("agent_epoch", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_membership_user"),
        sa.CheckConstraint(
            "role IN ('owner','member','viewer')", name="ck_membership_role"
        ),
        sa.CheckConstraint(
            "status IN ('active','suspended','removed')", name="ck_membership_status"
        ),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_table(
        "project_access",
        sa.Column(
            "membership_id",
            sa.String(36),
            sa.ForeignKey("memberships.id"),
            primary_key=True,
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("records.id"), primary_key=True
        ),
    )
    op.create_table(
        "oauth_identities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("issuer", "subject", name="uq_oauth_identity"),
    )
    op.create_index("ix_oauth_identities_user_id", "oauth_identities", ["user_id"])
    op.create_table(
        "invitations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("project_ids", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column(
            "created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "accepted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "oauth_logins",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("verifier", sa.String(128), nullable=False),
        sa.Column("nonce", sa.String(128), nullable=False),
        sa.Column("invitation_hash", sa.String(64), nullable=True),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index("ix_oauth_logins_expires_at", "oauth_logins", ["expires_at"])
    op.create_table(
        "capacity_links",
        sa.Column(
            "record_id", sa.String(36), sa.ForeignKey("records.id"), primary_key=True
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=False,
            unique=True,
        ),
    )
    op.create_table(
        "mention_notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "comment_id", sa.String(36), sa.ForeignKey("comments.id"), nullable=False
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "comment_id", name="uq_mention_notification"),
    )
    op.create_index(
        "ix_mention_notifications_user_id", "mention_notifications", ["user_id"]
    )
    op.create_index(
        "ix_mention_notifications_comment_id", "mention_notifications", ["comment_id"]
    )
    with op.batch_alter_table("proposals") as batch:
        batch.add_column(sa.Column("initiating_user_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("agent_identity", sa.String(180), nullable=True))
        batch.create_foreign_key(
            "fk_proposals_initiator", "users", ["initiating_user_id"], ["id"]
        )
    with op.batch_alter_table("comments") as batch:
        batch.add_column(sa.Column("initiating_user_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column(
                "mentions", sa.JSON(), nullable=False, server_default=sa.text("'[]'")
            )
        )
        batch.create_foreign_key(
            "fk_comments_initiator", "users", ["initiating_user_id"], ["id"]
        )
    from app.config import settings

    config = settings()
    conn = op.get_bind()
    conn.execute(
        sa.text("INSERT INTO workspaces (id,name) VALUES (:id,:name)"),
        {"id": "workspace", "name": config.workspace_name},
    )
    owner = conn.execute(
        sa.text("SELECT id FROM users WHERE email=:email"),
        {"email": config.owner_email.strip().lower()},
    ).scalar()
    if owner:
        conn.execute(
            sa.text("UPDATE users SET email_verified=:verified WHERE id=:id"),
            {"verified": True, "id": owner},
        )
        conn.execute(
            sa.text(
                "INSERT INTO memberships (id,workspace_id,user_id,role,status,agent_enabled,agent_epoch,version) VALUES (:id,'workspace',:user,'owner','active',:enabled,1,1)"
            ),
            {"id": str(uuid4()), "user": owner, "enabled": True},
        )
        conn.execute(
            sa.text(
                "UPDATE proposals SET initiating_user_id=:user,agent_identity='legacy-local-agent'"
            ),
            {"user": owner},
        )
        conn.execute(
            sa.text(
                "UPDATE comments SET initiating_user_id=CASE WHEN author_type='agent' THEN :user ELSE author_user_id END"
            ),
            {"user": owner},
        )
        # Preserve only the previously EXPLICIT owner mapping, never map by email.
        from app.mcp.http import HttpSettings

        oauth = HttpSettings()
        if oauth.oauth_owner_id == owner and oauth.oauth_issuer and oauth.oauth_subject:
            conn.execute(
                sa.text(
                    "INSERT INTO oauth_identities (id,issuer,subject,user_id,enabled) VALUES (:id,:issuer,:subject,:user,:enabled)"
                ),
                {
                    "id": str(uuid4()),
                    "issuer": oauth.oauth_issuer,
                    "subject": oauth.oauth_subject,
                    "user": owner,
                    "enabled": True,
                },
            )


def downgrade():
    with op.batch_alter_table("comments") as batch:
        batch.drop_constraint("fk_comments_initiator", type_="foreignkey")
        batch.drop_column("initiating_user_id")
        batch.drop_column("mentions")
    with op.batch_alter_table("proposals") as batch:
        batch.drop_constraint("fk_proposals_initiator", type_="foreignkey")
        batch.drop_column("initiating_user_id")
        batch.drop_column("agent_identity")
    for table in (
        "mention_notifications",
        "capacity_links",
        "oauth_logins",
        "invitations",
        "oauth_identities",
        "project_access",
        "memberships",
        "workspaces",
    ):
        op.drop_table(table)
    with op.batch_alter_table("users") as batch:
        batch.drop_column("email_verified")

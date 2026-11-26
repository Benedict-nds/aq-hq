"""Native invitation verification and recovery; preserve all credential hashes."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "local_password_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    # OAuth-generated unusable hashes remain disabled. Preserve the original
    # owner's native password and pre-existing accounts without OAuth mappings.
    from app.config import settings

    op.get_bind().execute(
        sa.text(
            "UPDATE users SET local_password_enabled=:enabled WHERE email=:owner OR NOT EXISTS (SELECT 1 FROM oauth_identities WHERE oauth_identities.user_id=users.id)"
        ),
        {"enabled": True, "owner": settings().owner_email.strip().lower()},
    )
    op.create_table(
        "email_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("purpose", sa.String(12), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column(
            "invitation_id",
            sa.String(36),
            sa.ForeignKey("invitations.id"),
            nullable=True,
        ),
        sa.Column("expires_at", sa.Integer(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "purpose IN ('enrollment','reset')", name="ck_email_token_purpose"
        ),
    )
    for field in ("user_id", "invitation_id", "expires_at"):
        op.create_index("ix_email_tokens_" + field, "email_tokens", [field])
    op.create_table(
        "email_delivery_status",
        sa.Column("id", sa.String(20), primary_key=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_code", sa.String(40), nullable=True),
    )


def downgrade():
    op.drop_table("email_tokens")
    op.drop_table("email_delivery_status")
    # SQLite supports DROP COLUMN directly, preserving child FK relationships.
    op.drop_column("users", "local_password_enabled")

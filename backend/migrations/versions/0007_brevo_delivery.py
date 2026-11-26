"""Delivery claims, conservative free-tier budget and invitation request idempotency."""

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "email_dispatches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("purpose", sa.String(12), nullable=False),
        sa.Column("provider", sa.String(10), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("failure_code", sa.String(40), nullable=True),
        sa.Column("message_id", sa.String(254), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("purpose", "source_id", name="uq_email_dispatch_source"),
        sa.CheckConstraint(
            "state IN ('sending','accepted','failed','uncertain','skipped')",
            name="ck_email_dispatch_state",
        ),
    )
    op.create_table(
        "email_send_budgets",
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("reserved", sa.Integer(), nullable=False),
    )
    op.create_table(
        "invitation_requests",
        sa.Column("key_hash", sa.String(64), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column(
            "invitation_id",
            sa.String(36),
            sa.ForeignKey("invitations.id"),
            nullable=False,
        ),
    )


def downgrade():
    op.drop_table("invitation_requests")
    op.drop_table("email_send_budgets")
    op.drop_table("email_dispatches")

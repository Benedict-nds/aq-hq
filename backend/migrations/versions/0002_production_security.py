"""Revocable owner sessions, shared throttling and integrity constraints."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "owner_sessions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index("ix_owner_sessions_expires_at", "owner_sessions", ["expires_at"])
    op.create_table(
        "login_buckets",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("window", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
    )
    op.create_index("ix_login_buckets_window", "login_buckets", ["window"])
    # Batch mode preserves existing SQLite data; PostgreSQL uses ALTER TABLE.
    with op.batch_alter_table("records") as batch:
        batch.create_check_constraint("ck_records_version", "version > 0")
    with op.batch_alter_table("proposals") as batch:
        batch.create_check_constraint("ck_proposals_version", "version > 0")
        batch.create_check_constraint(
            "ck_proposals_status", "status IN ('pending', 'approved', 'rejected')"
        )


def downgrade():
    with op.batch_alter_table("proposals") as batch:
        batch.drop_constraint("ck_proposals_status", type_="check")
        batch.drop_constraint("ck_proposals_version", type_="check")
    with op.batch_alter_table("records") as batch:
        batch.drop_constraint("ck_records_version", type_="check")
    op.drop_table("owner_sessions")
    op.drop_table("login_buckets")

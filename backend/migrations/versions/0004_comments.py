"""Persistent project/task comments; additive migration preserving existing records."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "record_id", sa.String(36), sa.ForeignKey("records.id"), nullable=False
        ),
        sa.Column("record_kind", sa.String(30), nullable=False),
        sa.Column(
            "parent_id", sa.String(36), sa.ForeignKey("comments.id"), nullable=True
        ),
        sa.Column("author_type", sa.String(10), nullable=False),
        sa.Column(
            "author_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("version > 0", name="ck_comments_version"),
        sa.CheckConstraint(
            "record_kind IN ('projects', 'tasks')", name="ck_comments_kind"
        ),
        sa.CheckConstraint(
            "(author_type = 'owner' AND author_user_id IS NOT NULL) OR (author_type = 'agent' AND author_user_id IS NULL)",
            name="ck_comments_author",
        ),
    )
    op.create_index(
        "ix_comments_thread_page",
        "comments",
        ["record_kind", "record_id", "parent_id", "created_at", "id"],
    )
    op.create_index("ix_comments_record_id", "comments", ["record_id"])
    op.create_index("ix_comments_parent_id", "comments", ["parent_id"])


def downgrade():
    op.drop_table("comments")

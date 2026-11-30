"""One-level task relationships and non-cascading task tombstones."""

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "records", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    records = sa.table(
        "records",
        sa.column("id", sa.String),
        sa.column("kind", sa.String),
        sa.column("data", sa.JSON),
    )
    conn = op.get_bind()
    for row in conn.execute(
        sa.select(records.c.id, records.c.data).where(records.c.kind == "tasks")
    ).all():
        # Preserve IDs, versions, timestamps and every existing task field.
        data = dict(row.data)
        data.setdefault("parent_task_id", None)
        conn.execute(records.update().where(records.c.id == row.id).values(data=data))


def downgrade():
    conn = op.get_bind()
    records = sa.table(
        "records",
        sa.column("id", sa.String),
        sa.column("kind", sa.String),
        sa.column("data", sa.JSON),
        sa.column("deleted_at", sa.DateTime(timezone=True)),
    )
    rows = conn.execute(sa.select(records).where(records.c.kind == "tasks")).all()
    if any(row.data.get("parent_task_id") or row.deleted_at for row in rows):
        raise RuntimeError(
            "Detach subtasks and review deleted-task recovery before downgrade"
        )
    for row in rows:
        data = dict(row.data)
        data.pop("parent_task_id", None)
        conn.execute(records.update().where(records.c.id == row.id).values(data=data))
    op.drop_column("records", "deleted_at")

"""Stable display references; preserve UUIDs, payloads, versions and timestamps."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    numbers = op.create_table(
        "reference_numbers",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sqlite_autoincrement=True,
    )
    conn = op.get_bind()
    for name in ("records", "proposals"):
        op.add_column(name, sa.Column("reference_number", sa.Integer(), nullable=True))
        table = sa.table(name, sa.column("id", sa.String()),
                         sa.column("created_at", sa.DateTime()),
                         sa.column("reference_number", sa.Integer()))
        for record_id in conn.execute(sa.select(table.c.id).order_by(table.c.created_at, table.c.id)).scalars().all():
            number = conn.execute(numbers.insert().values()).inserted_primary_key[0]
            conn.execute(table.update().where(table.c.id == record_id).values(reference_number=number))
        with op.batch_alter_table(name) as batch:
            if name == "proposals":
                batch.drop_constraint("ck_proposals_status", type_="check")
                batch.create_check_constraint("ck_proposals_status", "status IN ('pending', 'approved', 'rejected', 'withdrawn')")
            batch.alter_column("reference_number", existing_type=sa.Integer(), nullable=False)
            batch.create_unique_constraint(f"uq_{name}_reference_number", ["reference_number"])


def downgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM proposals WHERE status='withdrawn'")):
        raise RuntimeError("Withdrawn proposals cannot be represented in the older schema")
    for name in ("proposals", "records"):
        with op.batch_alter_table(name) as batch:
            if name == "proposals":
                batch.drop_constraint("ck_proposals_status", type_="check")
                batch.create_check_constraint("ck_proposals_status", "status IN ('pending', 'approved', 'rejected')")
            batch.drop_constraint(f"uq_{name}_reference_number", type_="unique")
            batch.drop_column("reference_number")
    op.drop_table("reference_numbers")

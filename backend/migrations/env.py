from alembic import context
from app.db import engine, Base
from app import models


def run():
    with engine.connect() as connection:
        sqlite = connection.dialect.name == "sqlite"
        if sqlite:
            # Batch alterations preserve populated self-referencing comments.
            # Disable enforcement only on this migration connection; validate
            # every FK before commit and restore enforcement afterward.
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
        context.configure(
            connection=connection, target_metadata=Base.metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()
            if (
                sqlite
                and connection.exec_driver_sql("PRAGMA foreign_key_check").fetchone()
            ):
                raise RuntimeError("Migration foreign-key verification failed")
        if sqlite:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")


run()

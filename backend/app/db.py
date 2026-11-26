from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings


class Base(DeclarativeBase):
    pass


url = settings().database_url
engine = create_engine(
    url,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args={"check_same_thread": False, "timeout": 15}
    if url.startswith("sqlite")
    else {
        "connect_timeout": 5,
        "options": "-c statement_timeout=30000 -c lock_timeout=10000",
    },
    **(
        {}
        if url.startswith("sqlite")
        else {
            "pool_size": settings().db_pool_size,
            "max_overflow": 5,
            "pool_recycle": 1800,
        }
    ),
)
if url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def sqlite_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db


def lock_workspace(db):
    """Serialize validations + writes in this shared workspace.

    Record counters alone cannot prevent cross-record dependency write skew.
    PostgreSQL's transaction lock is shared by every REST/MCP process.
    """
    if db.bind.dialect.name == "postgresql":
        from sqlalchemy import text

        db.execute(text("SELECT pg_advisory_xact_lock(1095848273)"))
    elif db.bind.dialect.name == "sqlite":
        from sqlalchemy import text

        # Acquire the local writer lock BEFORE permission/count validations.
        # A no-op row update prevents cross-member last-owner write skew.
        db.execute(text("UPDATE workspaces SET name=name WHERE id='workspace'"))

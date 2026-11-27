"""Explicit fresh-install owner creation. Never runs during service startup."""

import os
import sys
from getpass import getpass
import re
from sqlalchemy import select
from .config import settings
from .db import Base, SessionLocal, lock_workspace
from .models import User
from .security import passwords


def validate_credentials(email, password, expected_email):
    email = email.strip().lower()
    if (
        not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", email)
        or email != expected_email.strip().lower()
    ):
        raise ValueError("BOOTSTRAP_OWNER_EMAIL must match the configured OWNER_EMAIL")
    if (
        not 16 <= len(password) <= 128
        or not password.strip()
        or "\x00" in password
        or any(word in password.lower() for word in ("password", "change-me", "demo"))
    ):
        raise ValueError(
            "Use a unique strong BOOTSTRAP_OWNER_PASSWORD of 16–128 characters"
        )
    return email


def create_initial_owner(db, email, password):
    from . import models  # noqa: F401 - register all tables for the empty-install check.
    from .members import bootstrap_owner

    lock_workspace(db)
    # Allow only the migration's workspace seed. Imported accounts, records,
    # grants, identities or audit history must never be bootstrapped over.
    for table in Base.metadata.sorted_tables:
        if table.name != "workspaces" and db.execute(select(table).limit(1)).first():
            raise ValueError(
                "Database is not empty. Bootstrap refused; existing accounts and credentials are unchanged"
            )
    user = User(
        email=email, password_hash=passwords.hash(password), email_verified=True
    )
    db.add(user)
    db.flush()
    bootstrap_owner(db, user)
    return user.id


def main():
    config = settings()
    email = os.environ.get("BOOTSTRAP_OWNER_EMAIL", config.owner_email)
    password = os.environ.get("BOOTSTRAP_OWNER_PASSWORD", "")
    if not password and sys.stdin.isatty():
        password = getpass("New initial owner password (hidden, 16–128 characters): ")
        if password != getpass("Confirm initial owner password (hidden): "):
            raise ValueError("Bootstrap passwords do not match")
    email = validate_credentials(email, password, config.owner_email)
    with SessionLocal.begin() as db:
        user_id = create_initial_owner(db, email, password)
    print("Initial owner created. User ID: " + user_id)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit(
            "Bootstrap failed; no credentials are printed. Inspect database configuration privately"
        ) from None

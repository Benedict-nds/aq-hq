"""Interactive owner password rotation. No password arguments/environment reset."""

from getpass import getpass
import sys
from sqlalchemy import delete, select
from .config import settings
from .db import SessionLocal
from .models import Audit, OwnerSession, User
from .security import passwords


def rotate(db, current, replacement):
    user = db.scalar(
        select(User)
        .where(User.email == settings().owner_email.strip().lower())
        .with_for_update()
    )
    if user is None or not passwords.verify(current, user.password_hash):
        raise ValueError("Current owner password is incorrect")
    if (
        len(replacement) < 16
        or replacement == current
        or any(
            word in replacement.lower() for word in ("password", "change-me", "demo")
        )
    ):
        raise ValueError("Use a different strong password of at least 16 characters")
    user.password_hash = passwords.hash(replacement)
    user.local_password_enabled=True
    db.execute(delete(OwnerSession).where(OwnerSession.user_id == user.id))
    db.add(
        Audit(
            actor=user.email,
            action="owner.password_changed",
            record_id=user.id,
            detail={"sessions_revoked": True},
        )
    )


def main():
    if not sys.stdin.isatty():
        raise SystemExit("Run in an interactive terminal; do not pipe passwords")
    current = getpass("Current AQ owner password: ")
    replacement = getpass("New AQ owner password: ")
    if replacement != getpass("Confirm new password: "):
        raise SystemExit("Passwords do not match; no change made")
    try:
        with SessionLocal.begin() as db:
            rotate(db, current, replacement)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print("Owner password updated; existing owner sessions revoked.")


if __name__ == "__main__":
    main()

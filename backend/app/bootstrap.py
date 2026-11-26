"""Create the initial owner after running migrations. Never overwrites an owner."""

from sqlalchemy import select
from .db import SessionLocal
from .models import User
from .config import settings
from .security import passwords


def main():
    config = settings()
    with SessionLocal.begin() as db:
        email = config.owner_email.strip().lower()
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            user = User(
                email=email,
                password_hash=passwords.hash(config.owner_password),
                email_verified=True,
            )
            db.add(user)
            db.flush()
            print("Owner created.")
        else:
            print("Owner already exists; credentials unchanged.")
        from .members import bootstrap_owner

        bootstrap_owner(db, user)


if __name__ == "__main__":
    main()

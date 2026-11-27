"""Fresh-install credentials never become a runtime password/reset mechanism."""

from secrets import token_urlsafe
import pytest
from sqlalchemy import select, delete
from app.bootstrap import validate_credentials, create_initial_owner
from app.db import SessionLocal, Base
from app.models import User, Membership, OAuthIdentity, Workspace
from app.security import passwords


def empty_install():
    with SessionLocal.begin() as db:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(delete(table))
        db.add(Workspace(id="workspace", name="Fresh workspace"))


@pytest.mark.parametrize(
    "email,password",
    [
        ("", token_urlsafe(24)),
        ("other@example.com", token_urlsafe(24)),
        ("owner@example.com", ""),
        ("owner@example.com", "demo-password-123456"),
        ("owner@example.com", " " * 20),
        ("owner@example.com", "x" * 129),
    ],
)
def test_bootstrap_rejects_missing_mismatched_or_weak_credentials(email, password):
    with pytest.raises(ValueError):
        validate_credentials(email, password, "owner@example.com")


def test_fresh_bootstrap_hashes_password_and_repeated_bootstrap_refuses(client):
    empty_install()
    secret = token_urlsafe(24)
    email = validate_credentials(" OWNER@example.com ", secret, "owner@example.com")
    with SessionLocal.begin() as db:
        uid = create_initial_owner(db, email, secret)
    with SessionLocal() as db:
        u = db.get(User, uid)
        m = db.scalar(select(Membership).where(Membership.user_id == uid))
        original = u.password_hash
        assert original != secret and passwords.verify(secret, original)
        assert u.email_verified and u.local_password_enabled
        assert m.role == "owner" and m.status == "active"
    with pytest.raises(ValueError, match="not empty"):
        with SessionLocal.begin() as db:
            create_initial_owner(db, email, token_urlsafe(24))
    with SessionLocal() as db:
        assert db.get(User, uid).password_hash == original


def test_bootstrap_refuses_imported_account_without_changing_identity_or_membership(
    client,
):
    with SessionLocal.begin() as db:
        user = db.scalar(select(User))
        uid = user.id
        original = user.password_hash
        member = db.scalar(select(Membership).where(Membership.user_id == uid))
        role = member.role
        db.add(
            OAuthIdentity(
                issuer="https://issuer.example/",
                subject="google-oauth2|explicit",
                user_id=uid,
            )
        )
    with pytest.raises(ValueError, match="not empty"):
        with SessionLocal.begin() as db:
            create_initial_owner(db, "different@example.com", token_urlsafe(24))
    with SessionLocal() as db:
        assert db.get(User, uid).password_hash == original
        assert (
            db.scalar(select(Membership).where(Membership.user_id == uid)).role == role
        )
        assert (
            db.scalar(
                select(OAuthIdentity).where(
                    OAuthIdentity.subject == "google-oauth2|explicit"
                )
            ).user_id
            == uid
        )
        assert len(list(db.scalars(select(User)))) == 1

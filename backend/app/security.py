from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_hex
from time import time
from threading import BoundedSemaphore
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import delete, case
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
import jwt
from .config import settings
from .db import get_db
from .models import User, OwnerSession, LoginBucket
from . import access
from sqlalchemy import select

passwords = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
# Equal-cost verification for unknown accounts avoids an obvious timing oracle.
_dummy_hash = passwords.hash(token_hex(24))
# Bound Argon2's concurrent memory demand even when requests pass rate limits.
password_verification_slots = BoundedSemaphore(2)


def actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db=Depends(get_db),
):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Sign in required")
    token = credentials.credentials
    if compare_digest(token.encode(), settings().agent_api_key.encode()):
        user = db.scalar(
            select(User).where(User.email == settings().owner_email.strip().lower())
        )
        return access.principal_for(
            db, user.id if user else "", agent=True, identity_id="legacy-local-agent"
        )
    try:
        # Server-only delegated credential minted per MCP call. No client user headers.
        header = jwt.decode(
            token,
            settings().jwt_secret,
            algorithms=["HS256"],
            audience="aq-internal",
            issuer="aq-mcp",
            options={"require": ["sub", "exp", "iat", "identity_id", "epoch"]},
        )
    except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
        header = None
    if header:
        principal = access.Principal(
            "", header["sub"], True, header["identity_id"], header["epoch"]
        )
        access.membership(db, principal)
        principal.email = db.get(User, principal.user_id).email
        return principal
    try:
        claims = jwt.decode(
            token,
            settings().jwt_secret,
            algorithms=["HS256"],
            audience="aq-workspace",
            issuer="aq-workspace",
            options={"require": ["exp", "iat", "sub", "jti"]},
        )
        session = db.get(OwnerSession, claims["jti"])
        user = db.get(User, claims["sub"])
        if (
            session
            and session.user_id == claims["sub"]
            and session.expires_at > int(time())
            and user
        ):
            try:
                return access.principal_for(db, user.id)
            except HTTPException:
                raise HTTPException(401, "Session expired or invalid") from None
    except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
        pass
    raise HTTPException(401, "Session expired or invalid")


def owner(identity=Depends(actor), db=Depends(get_db)):
    access.require_owner(db, identity)
    return identity


def human(identity=Depends(actor)):
    if access.is_agent(identity):
        raise HTTPException(403, "Agents must submit proposals")
    return identity


def agent_token(user_id, identity_id, epoch):
    return jwt.encode(
        {
            "sub": user_id,
            "identity_id": identity_id,
            "epoch": epoch,
            "iat": int(time()),
            "exp": int(time()) + 30,
            "iss": "aq-mcp",
            "aud": "aq-internal",
        },
        settings().jwt_secret,
        algorithm="HS256",
    )


def issue_token(user, db):
    current = datetime.now(timezone.utc)
    expires = current + timedelta(seconds=settings().session_seconds)
    session_id = token_hex(32)
    db.execute(delete(OwnerSession).where(OwnerSession.expires_at <= int(time())))
    db.add(
        OwnerSession(
            id=session_id, user_id=user.id, expires_at=int(expires.timestamp())
        )
    )
    return jwt.encode(
        {
            "sub": user.id,
            "jti": session_id,
            "iat": current,
            "exp": expires,
            "aud": "aq-workspace",
            "iss": "aq-workspace",
        },
        settings().jwt_secret,
        algorithm="HS256",
    )


def throttle_login(db, host, email):
    """Atomic fixed-window counters shared by workers, storing no raw IP/email.

    Commit counters before password verification so failed requests count too.
    PostgreSQL/SQLite upserts handle concurrent first requests safely.
    """
    window = int(time()) // 60
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    denied = False
    db.execute(delete(LoginBucket).where(LoginBucket.window < window - 2))
    for value, limit in (("ip:" + host, 10), ("account:" + email, 30)):
        key = sha256(value.encode()).hexdigest()
        statement = insert(LoginBucket).values(key=key, window=window, attempts=1)
        statement = statement.on_conflict_do_update(
            index_elements=[LoginBucket.key],
            set_={
                "window": window,
                "attempts": case(
                    (LoginBucket.window == window, LoginBucket.attempts + 1), else_=1
                ),
            },
        ).returning(LoginBucket.attempts)
        denied |= db.scalar(statement) > limit
    db.commit()
    if denied:
        raise HTTPException(
            429,
            "Too many attempts. Try again in a minute.",
            headers={"Retry-After": "60"},
        )


def throttle_action(db, host, namespace, identifier, ip_limit=10, identity_limit=5):
    """Independent per-minute budgets, same atomic shared counter mechanism."""
    window = int(time()) // 60
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    denied = False
    for value, limit in (
        (namespace + ":ip:" + host, ip_limit),
        (namespace + ":identity:" + identifier, identity_limit),
    ):
        key = sha256(value.encode()).hexdigest()
        statement = insert(LoginBucket).values(key=key, window=window, attempts=1)
        statement = statement.on_conflict_do_update(
            index_elements=[LoginBucket.key],
            set_={
                "window": window,
                "attempts": case(
                    (LoginBucket.window == window, LoginBucket.attempts + 1), else_=1
                ),
            },
        ).returning(LoginBucket.attempts)
        denied |= db.scalar(statement) > limit
    db.execute(delete(LoginBucket).where(LoginBucket.window < window - 2))
    db.commit()
    if denied:
        raise HTTPException(
            429,
            "Too many attempts. Try again in a minute.",
            headers={"Retry-After": "60"},
        )

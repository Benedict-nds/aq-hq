import os
import tempfile
from pathlib import Path

_root = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = os.environ.get(
    "AQ_TEST_DATABASE_URL", "sqlite:///" + str(Path(_root.name) / "tests.db")
)
os.environ["JWT_SECRET"] = "test-signing-secret-at-least-32-characters"
os.environ["AGENT_API_KEY"] = "test-agent-key-at-least-32-characters"
os.environ["OWNER_PASSWORD"] = "test-owner-password"
os.environ["OWNER_EMAIL"] = "owner@example.com"
os.environ["ENVIRONMENT"] = "test"
os.environ["MAIL_PROVIDER"] = "none"
# Integration tests must never start a live provider worker from private .env settings.
os.environ["GITHUB_ENABLED"] = "false"
os.environ["ALLOWED_HOSTS"] = "localhost,127.0.0.1,testserver"
os.environ["CORS_ORIGINS"] = "http://localhost:5173"
os.environ["API_URL"] = "http://127.0.0.1:8000"
# Never let live OAuth settings or credentials influence protocol tests.
for key in list(os.environ):
    if key.startswith("MCP_"):
        del os.environ[key]
os.environ["MCP_AUTH_MODE"] = "tunnel"

import pytest
from fastapi.testclient import TestClient
from app.db import Base, engine, SessionLocal
from app.models import User
from app.security import passwords
from app.main import app


@pytest.fixture
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as db:
        user = User(
            email="owner@example.com",
            password_hash=passwords.hash("test-owner-password"),
        )
        db.add(user)
        db.flush()
        from app.members import bootstrap_owner

        bootstrap_owner(db, user)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def owner(client):
    token = client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "test-owner-password"},
    ).json()["access_token"]
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def agent():
    return {"Authorization": "Bearer " + os.environ["AGENT_API_KEY"]}

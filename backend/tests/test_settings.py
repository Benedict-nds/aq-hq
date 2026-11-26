from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal
from app.models import User, IntegrationEvidence, OAuthIdentity, Workspace
from app.mcp.http import HttpSettings
from app.integration import binding_id as base_binding


def binding_id(config):
    with SessionLocal() as db:
        linked = db.scalar(
            select(OAuthIdentity).where(
                OAuthIdentity.issuer == config.oauth_issuer,
                OAuthIdentity.subject == config.oauth_subject,
            )
        )
        return base_binding(config, config.oauth_owner_id, linked.id)


def configured(monkeypatch):
    with SessionLocal() as db:
        owner_id = db.scalar(select(User.id).where(User.email == "owner@example.com"))
    config = HttpSettings(
        _env_file=None,
        auth_mode="oauth",
        resource_url="https://aq.example/mcp",
        oauth_issuer="https://issuer.example/",
        oauth_jwks_url="https://issuer.example/jwks",
        oauth_subject="auth0|settings-owner",
        oauth_client_id="settings-client",
        oauth_owner_id=owner_id,
        oauth_tunnel_id="",
    )
    with SessionLocal.begin() as db:
        db.add(
            OAuthIdentity(
                issuer=config.oauth_issuer,
                subject=config.oauth_subject,
                user_id=owner_id,
            )
        )
    monkeypatch.setattr("app.mcp.http.HttpSettings", lambda: config)
    return config


def test_settings_is_owner_only_and_no_internal_config(
    client, owner, agent, monkeypatch
):
    config = configured(monkeypatch)
    with SessionLocal.begin() as db:
        db.get(Workspace, "workspace").name = "AQ delivery workspace"
    assert client.get("/api/workspace/settings").status_code == 401
    assert client.get("/api/workspace/settings", headers=agent).status_code == 403
    response = client.get("/api/workspace/settings", headers=owner)
    assert response.status_code == 200
    data = response.json()
    assert data["workspace"]["name"] == "AQ delivery workspace"
    assert data["workspace"]["owner"] == "owner@example.com"
    assert "Only the workspace owner" in data["workspace"]["approval_requirement"]
    assert data["integration"]["status"] == "configured"
    assert data["integration"]["last_authenticated_request_at"] is None
    assert data["integration"]["last_successful_verification_at"] is None
    for private in (
        config.oauth_issuer,
        config.oauth_jwks_url,
        config.oauth_subject,
        config.oauth_client_id,
        settings().agent_api_key,
        settings().jwt_secret,
    ):
        assert private not in response.text
    with SessionLocal() as db:
        assert db.get(IntegrationEvidence, binding_id(config)) is None


def test_incomplete_mapping_and_changed_configuration_do_not_inherit_status(
    client, owner, monkeypatch
):
    config = configured(monkeypatch)
    from app.integration import observe

    observe(binding_id(config))
    first = client.get("/api/workspace/settings", headers=owner).json()["integration"]
    assert first["status"] == "activity_observed"
    assert first["last_authenticated_request_at"] is not None
    assert first["last_successful_verification_at"] is None
    config.oauth_client_id = "replacement-client"
    reset = client.get("/api/workspace/settings", headers=owner).json()["integration"]
    assert (
        reset["status"] == "configured"
        and reset["last_authenticated_request_at"] is None
    )
    with SessionLocal.begin() as db:
        linked = db.scalar(
            select(OAuthIdentity).where(OAuthIdentity.user_id == config.oauth_owner_id)
        )
        linked.enabled = False
    incomplete = client.get("/api/workspace/settings", headers=owner).json()[
        "integration"
    ]
    assert incomplete["status"] == "disabled"
    assert incomplete["configuration_ready"] is True
    assert "disabled" in incomplete["next_step"]


def test_verification_requires_read_before_proposal_and_matching_saved_version(
    client, owner, agent, monkeypatch
):
    from app.integration import observe

    config = configured(monkeypatch)
    binding = binding_id(config)
    observe(binding)
    row = client.post(
        "/api/records/projects", headers=owner, json={"name": "Proof boundaries"}
    ).json()
    path = "/api/records/projects/" + row["id"]

    def proposal(key, current):
        return client.post(
            "/api/proposals",
            headers=agent,
            json={
                "request_key": key,
                "explanation": "Synthetic verification proof",
                "operations": [
                    {
                        "kind": "projects",
                        "action": "update",
                        "record_id": row["id"],
                        "expected_version": current["version"],
                        "data": {**current["data"], "name": "Proposed name"},
                    }
                ],
            },
        ).json()

    # A proposal created BEFORE the integration's read cannot qualify via retry.
    first = proposal("before-read", row)
    observe(binding, "GET", path, row)
    observe(binding, "POST", "/api/proposals", first)
    client.post(f"/api/proposals/{first['id']}/approved", headers=owner)
    saved = client.get(path, headers=owner).json()
    observe(binding, "GET", path, saved)
    assert (
        client.get("/api/workspace/settings", headers=owner).json()["integration"][
            "last_successful_verification_at"
        ]
        is None
    )
    # A properly ordered, approved proposal still needs its exact saved version.
    second = proposal("new-version-proof", saved)
    observe(binding, "POST", "/api/proposals", second)
    client.post(f"/api/proposals/{second['id']}/approved", headers=owner)
    approved = client.get(path, headers=owner).json()
    changed = client.put(
        path,
        headers=owner,
        json={
            "expected_version": approved["version"],
            "data": {**approved["data"], "name": "Later owner edit"},
        },
    ).json()
    observe(binding, "GET", path, changed)
    assert (
        client.get("/api/workspace/settings", headers=owner).json()["integration"][
            "last_successful_verification_at"
        ]
        is None
    )

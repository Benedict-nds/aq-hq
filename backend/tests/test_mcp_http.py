import json
from time import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import User, IntegrationEvidence, OAuthIdentity, Membership

from app.main import app
from app.mcp import server
from app.mcp.http import AGENT_SCOPE, HttpSettings, create_app
from app.integration import binding_id

TOKEN = "synthetic-tunnel-key-for-http-tests-only"
ACCEPT = {"Accept": "application/json, text/event-stream"}
TUNNEL_HEADERS = {**ACCEPT, "Authorization": f"Bearer {TOKEN}"}


def rpc(mcp, method, params=None, headers=TUNNEL_HEADERS):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        payload["params"] = params
    return mcp.post("/mcp", json=payload, headers=headers)


def tool(mcp, name, arguments=None, headers=TUNNEL_HEADERS):
    response = rpc(
        mcp, "tools/call", {"name": name, "arguments": arguments or {}}, headers
    )
    assert response.status_code == 200
    result = response.json()["result"]
    assert not result.get("isError"), result
    return [json.loads(block["text"]) for block in result["content"]]


@pytest.fixture
def mcp(monkeypatch):
    def private_rest_client(**options):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), **options)

    monkeypatch.setattr(
        server, "httpx", SimpleNamespace(AsyncClient=private_rest_client)
    )
    with TestClient(
        create_app(HttpSettings(tunnel_token=TOKEN)), base_url="http://127.0.0.1:8765"
    ) as transport:
        yield transport


def test_streamable_http_requires_credential(mcp, agent, owner):
    for auth in ({}, {"Authorization": "Bearer invalid"}, agent, owner):
        headers = {**ACCEPT, **auth}
        assert rpc(mcp, "tools/list", headers=headers).status_code == 401
        assert (
            rpc(mcp, "tools/call", {"name": "list_records"}, headers).status_code == 401
        )
        assert (
            rpc(mcp, "tools/call", {"name": "propose_changes"}, headers).status_code
            == 401
        )
    assert (
        rpc(
            mcp, "tools/list", headers={**TUNNEL_HEADERS, "Host": "untrusted.example"}
        ).status_code
        == 421
    )
    assert (
        rpc(
            mcp,
            "tools/list",
            headers={**TUNNEL_HEADERS, "Origin": "https://untrusted.example"},
        ).status_code
        == 403
    )
    assert mcp.get("/api/records/projects", headers=TUNNEL_HEADERS).status_code == 404


def test_streamable_http_proposal_requires_owner_and_can_be_read_back(
    mcp, client, owner, agent
):
    init = rpc(
        mcp,
        "initialize",
        {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "aq-test", "version": "1"},
        },
    )
    assert init.status_code == 200
    assert "tools" in init.json()["result"]["capabilities"]
    tools = rpc(mcp, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {
        "get_record_schemas",
        "list_records",
        "get_record",
        "get_team_workload",
        "propose_changes",
        "list_proposals",
        "get_activity",
        "list_comments",
        "list_comment_replies",
        "get_comment",
        "get_github_project",
        "get_github_task_links",
        "get_github_pull",
        "get_github_command",
        "withdraw_proposal",
    }
    assert (
        next(t for t in tools if t["name"] == "propose_changes")["annotations"][
            "readOnlyHint"
        ]
        is False
    )
    created = client.post(
        "/api/records/projects", headers=owner, json={"name": "Pilot"}
    )
    assert created.status_code == 201
    project_id = created.json()["id"]
    project = client.get(f"/api/records/projects/{project_id}", headers=owner).json()
    args = {"kind": "projects", "record_id": project_id}
    assert tool(mcp, "get_record", args) == [project]
    updated = {**project["data"], "name": "Pilot revision"}
    proposal_input = {
        "proposal": {
            "request_key": "mcp-test-update",
            "explanation": "Review the pilot name",
            "operations": [
                {
                    "action": "update",
                    **args,
                    "expected_version": project["version"],
                    "data": updated,
                }
            ],
        }
    }
    [proposal] = tool(mcp, "propose_changes", proposal_input)
    assert proposal["status"] == "pending"
    assert tool(mcp, "propose_changes", proposal_input)[0]["id"] == proposal["id"]
    assert tool(mcp, "get_record", args) == [project]

    route = f"/api/proposals/{proposal['id']}"
    assert client.post(f"{route}/approved", headers=agent).status_code == 403
    assert client.post(f"{route}/rejected", headers=agent).status_code == 403
    assert client.post(f"{route}/approved", headers=TUNNEL_HEADERS).status_code == 401
    approved = client.post(f"{route}/approved", headers=owner).json()
    [saved] = tool(mcp, "get_record", args)
    assert approved["status"] == "approved"
    assert saved["id"] == approved["result"][0]["id"] == project_id
    assert saved["version"] == project["version"] + 1
    assert saved["data"] == updated
    audit = tool(mcp, "get_activity")
    assert any(
        entry["action"] == "proposal.approved" and entry["actor"] == "owner@example.com"
        for entry in audit
    )

    with SessionLocal() as db:
        assert db.scalar(select(IntegrationEvidence)) is None


@pytest.fixture
def oauth_keys(monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "fetch_data",
        lambda self: {"keys": [{**jwk, "kid": "test-key"}]},
    )
    return private


@pytest.mark.parametrize("through_tunnel", [False, True])
def test_oauth_discovery_and_owner_token_checks(client, oauth_keys, through_tunnel):
    tunnel_id = "tunnel_" + "a" * 32
    origin = "https://127.0.0.1:8765" if through_tunnel else "https://aq.example"
    resource = origin + "/mcp"
    audience = (
        f"https://api.openai.com/v1/mcp/{tunnel_id}" if through_tunnel else resource
    )
    with SessionLocal() as db:
        owner_id = db.scalar(select(User.id).where(User.email == "owner@example.com"))
    config = HttpSettings(
        auth_mode="oauth",
        resource_url=resource,
        oauth_issuer="https://issuer.example/",
        oauth_jwks_url="https://issuer.example/jwks",
        oauth_subject="auth0|authorized-owner",
        oauth_owner_id=owner_id,
        oauth_client_id="authorized-chatgpt-client",
        oauth_tunnel_id=tunnel_id if through_tunnel else "",
    )

    with SessionLocal.begin() as db:
        db.add(
            OAuthIdentity(
                issuer=config.oauth_issuer,
                subject=config.oauth_subject,
                user_id=owner_id,
            )
        )

    def authorize(signing_key=oauth_keys, **override):
        claims = {
            "iss": config.oauth_issuer,
            "aud": audience,
            "sub": config.oauth_subject,
            "azp": config.oauth_client_id,
            "exp": int(time()) + 60,
            "scope": AGENT_SCOPE,
            **override,
        }
        token = jwt.encode(
            claims, signing_key, algorithm="RS256", headers={"kid": "test-key"}
        )
        return {**ACCEPT, "Authorization": "Bearer " + token}

    with TestClient(create_app(config), base_url=origin) as mcp:
        challenge = rpc(mcp, "tools/list", headers=ACCEPT)
        assert challenge.status_code == 401
        with SessionLocal() as db:
            assert db.get(IntegrationEvidence, binding_id(config)) is None
        metadata_url = origin + "/.well-known/oauth-protected-resource/mcp"
        assert (
            f'resource_metadata="{metadata_url}"'
            in challenge.headers["www-authenticate"]
        )
        metadata = mcp.get(metadata_url).json()
        assert metadata["resource"] == resource
        assert metadata["authorization_servers"] == [config.oauth_issuer]
        assert metadata["scopes_supported"] == [AGENT_SCOPE]
        assert rpc(mcp, "tools/list", headers=authorize()).status_code == 200
        assert (
            rpc(mcp, "tools/list", headers=authorize(scope="openid")).status_code == 403
        )
        wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        assert rpc(mcp, "tools/list", headers=authorize(wrong_key)).status_code == 401
        assert rpc(mcp, "tools/list", headers=TUNNEL_HEADERS).status_code == 401
        for claims in (
            {"iss": "https://other.example/"},
            {"aud": "https://other.example/mcp"},
            {"sub": "auth0|another-valid-user", "email": "owner@example.com"},
            {"azp": "another-auth0-client"},
            {"exp": 0},
            {"exp": None},
            {"exp": []},
            {"scope": None},
            {"azp": None},
            {"client_id": "conflicting-client"},
            {"nbf": int(time()) + 60},
        ):
            assert (
                rpc(mcp, "tools/list", headers=authorize(**claims)).status_code == 401
            )

        if through_tunnel:
            assert (
                rpc(mcp, "tools/list", headers=authorize(aud=resource)).status_code
                == 401
            )

        with SessionLocal.begin() as db:
            db.scalar(
                select(Membership).where(Membership.user_id == owner_id)
            ).status = "suspended"
        assert rpc(mcp, "tools/list", headers=authorize()).status_code == 401


def test_auth0_owner_token_can_propose_but_cannot_decide(
    client, owner, agent, monkeypatch, oauth_keys
):
    tunnel_id = "tunnel_" + "b" * 32
    origin = "https://127.0.0.1:8765"
    with SessionLocal() as db:
        owner_id = db.scalar(select(User.id).where(User.email == "owner@example.com"))
    config = HttpSettings(
        auth_mode="oauth",
        resource_url=origin + "/mcp",
        oauth_issuer="https://issuer.example/",
        oauth_jwks_url="https://issuer.example/jwks",
        oauth_subject="auth0|authorized-owner",
        oauth_owner_id=owner_id,
        oauth_client_id="authorized-chatgpt-client",
        oauth_tunnel_id=tunnel_id,
    )
    with SessionLocal.begin() as db:
        db.add(
            OAuthIdentity(
                issuer=config.oauth_issuer,
                subject=config.oauth_subject,
                user_id=owner_id,
            )
        )
    token = jwt.encode(
        {
            "iss": config.oauth_issuer,
            "aud": f"https://api.openai.com/v1/mcp/{tunnel_id}",
            "sub": config.oauth_subject,
            "client_id": config.oauth_client_id,
            "exp": int(time()) + 60,
            "scope": AGENT_SCOPE,
        },
        oauth_keys,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    oauth_headers = {**ACCEPT, "Authorization": "Bearer " + token}
    monkeypatch.setattr(
        server,
        "httpx",
        SimpleNamespace(
            AsyncClient=lambda **options: httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), **options
            )
        ),
    )
    created = client.post(
        "/api/records/projects", headers=owner, json={"name": "OAuth pilot"}
    )
    assert created.status_code == 201
    args = {"kind": "projects", "record_id": created.json()["id"]}
    monkeypatch.setattr("app.mcp.http.HttpSettings", lambda: config)

    def status():
        return client.get("/api/workspace/settings", headers=owner).json()[
            "integration"
        ]

    assert status()["status"] == "configured"
    with TestClient(create_app(config), base_url=origin) as mcp:
        assert rpc(mcp, "tools/list", headers=ACCEPT).status_code == 401
        assert status()["last_authenticated_request_at"] is None
        [project] = tool(mcp, "get_record", args, oauth_headers)
        assert status()["status"] == "activity_observed"
        payload = {
            "proposal": {
                "request_key": "auth0-test-update",
                "explanation": "Verify proposal isolation",
                "operations": [
                    {
                        "action": "update",
                        **args,
                        "expected_version": project["version"],
                        "data": {**project["data"], "name": "OAuth pilot approved"},
                    }
                ],
            }
        }
        [proposal] = tool(mcp, "propose_changes", payload, oauth_headers)
        assert proposal["status"] == "pending"
        assert tool(mcp, "get_record", args, oauth_headers) == [project]
        route = f"/api/proposals/{proposal['id']}"
        for decision in ("approved", "rejected"):
            assert (
                client.post(f"{route}/{decision}", headers=oauth_headers).status_code
                == 401
            )
            assert client.post(f"{route}/{decision}", headers=agent).status_code == 403
        assert client.post(f"{route}/approved", headers=owner).status_code == 200
        assert status()["last_successful_verification_at"] is None
        [saved] = tool(mcp, "get_record", args, oauth_headers)
        assert status()["status"] == "verified"
        assert status()["last_successful_verification_at"] is not None
        assert saved["data"]["name"] == "OAuth pilot approved"
        assert saved["version"] == project["version"] + 1


def test_http_refuses_incomplete_auth_configuration(agent):
    with pytest.raises(ValueError, match="MCP_TUNNEL_TOKEN"):
        create_app(HttpSettings(tunnel_token=""))
    with pytest.raises(ValueError, match="MCP_TUNNEL_TOKEN"):
        create_app(
            HttpSettings(tunnel_token=agent["Authorization"].removeprefix("Bearer "))
        )
    with pytest.raises(ValueError, match="MCP_RESOURCE_URL"):
        create_app(
            HttpSettings(auth_mode="oauth", resource_url="http://aq.example/mcp")
        )


def test_mcp_comment_read_and_proposed_reply(mcp, client, owner, agent):
    project = client.post(
        "/api/records/projects", headers=owner, json={"name": "Thread project"}
    ).json()
    base = f"/api/records/projects/{project['id']}/comments"
    root = client.post(base, headers=owner, json={"content": "Owner thread"}).json()
    args = {"kind": "projects", "record_id": project["id"]}
    assert tool(mcp, "list_comments", args)[0]["items"][0]["id"] == root["id"]
    p = tool(
        mcp,
        "propose_changes",
        {
            "proposal": {
                "request_key": "agent-reply",
                "explanation": "Propose a reply to the owner thread.",
                "operations": [
                    {
                        "kind": "comments",
                        "action": "create",
                        "data": {
                            "record_kind": "projects",
                            "record_id": project["id"],
                            "parent_id": root["id"],
                            "content": "<script>untrusted content</script>",
                        },
                    }
                ],
            }
        },
    )[0]
    reply_args = {**args, "comment_id": root["id"]}
    assert tool(mcp, "list_comment_replies", reply_args)[0]["items"] == []
    assert (
        client.post(f"/api/proposals/{p['id']}/approved", headers=agent).status_code
        == 403
    )
    saved = client.post(f"/api/proposals/{p['id']}/approved", headers=owner).json()[
        "result"
    ][0]
    assert (
        tool(mcp, "get_comment", {**args, "comment_id": saved["id"]})[0]["author"]
        == "AQ Agent"
    )
    assert (
        tool(mcp, "list_comment_replies", reply_args)[0]["items"][0]["content"]
        == "<script>untrusted content</script>"
    )


def test_oauth_rejection_diagnostics_are_sanitized(client, oauth_keys, monkeypatch):
    from app.mcp.http import auth_log

    messages = []
    monkeypatch.setattr(auth_log, "info", messages.append)
    config = HttpSettings(
        auth_mode="oauth",
        resource_url="https://aq.example/mcp",
        oauth_issuer="https://issuer.example/",
        oauth_jwks_url="https://issuer.example/jwks",
        oauth_client_id="authorized-chatgpt-client",
        oauth_tunnel_id="",
    )
    with SessionLocal.begin() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
        db.add(
            OAuthIdentity(
                issuer=config.oauth_issuer, subject="private-owner-subject", user_id=uid
            )
        )

    def token(**extra):
        return jwt.encode(
            {
                "iss": config.oauth_issuer,
                "aud": config.resource_url,
                "sub": "private-owner-subject",
                "scope": AGENT_SCOPE,
                "azp": config.oauth_client_id,
                "exp": int(time()) + 60,
                **extra,
            },
            oauth_keys,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )

    cases = [
        ({}, 401, "credentials_absent"),
        (
            {"Authorization": "Bearer " + token(aud="private-wrong-audience")},
            401,
            "audience_mismatch",
        ),
        (
            {"Authorization": "Bearer " + token(sub="private-unlinked-subject")},
            401,
            "identity_unlinked",
        ),
        ({"Authorization": "Bearer " + token(scope="openid")}, 403, "scope_missing"),
    ]
    with TestClient(create_app(config), base_url="https://aq.example") as mcp:
        for headers, status, category in cases:
            response = rpc(mcp, "tools/list", headers={**ACCEPT, **headers})
            assert response.status_code == status
            event = [
                json.loads(m)
                for m in messages
                if json.loads(m).get("event") == "oauth_rejection"
            ][-1]
            assert event["category"] == category
            assert event["credentials_present"] == bool(headers)
            assert event["request_id"] == response.headers["x-request-id"]
            assert set(event) == {
                "event",
                "at",
                "request_id",
                "status",
                "credentials_present",
                "category",
            }
            serialized = json.dumps(messages)
            for private in [
                "private-owner-subject",
                "private-unlinked-subject",
                "private-wrong-audience",
                headers.get("Authorization", "DO_NOT_MATCH"),
            ]:
                assert private not in serialized
        before = sum(json.loads(m).get("event") == "oauth_rejection" for m in messages)
        assert (
            rpc(
                mcp,
                "tools/list",
                headers={**ACCEPT, "Authorization": "Bearer " + token()},
            ).status_code
            == 200
        )
        assert (
            sum(json.loads(m).get("event") == "oauth_rejection" for m in messages)
            == before
        )


def test_streamable_http_withdrawal_is_scoped_and_does_not_apply(mcp, client, owner):
    [p] = tool(mcp, "propose_changes", {"proposal": {
        "request_key": "mcp-withdraw", "explanation": "Cancel this unused draft", "operations": [
            {"kind": "projects", "action": "create", "data": {"name": "Must never be created"}}
        ],
    }})
    [receipt] = tool(mcp, "withdraw_proposal", {"proposal_id": p["id"], "expected_version": p["version"]})
    assert receipt["status"] == "withdrawn"
    assert receipt["version"] == p["version"] + 1
    assert tool(mcp, "list_records", {"kind": "projects"}) == []
    assert client.post(f'/api/proposals/{p["id"]}/approved', headers=owner).status_code == 409

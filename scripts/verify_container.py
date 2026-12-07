"""Local-only, disposable production-image smoke test (no real AQ data).

Build the image first. This starts a private PostgreSQL 17 container and a
loopback-only app, tests migrations/auth/proposals/persistence, then removes only
its own containers/network. Generated credentials never enter command arguments.
"""

import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe
import subprocess
import tempfile
from time import sleep
from uuid import uuid4

import httpx


def wait_for_ready(client, attempts=60, interval=0.5):
    """Both listeners must serve traffic; MCP readiness alone cannot prove REST startup."""
    for attempt in range(attempts):
        try:
            if (
                client.get("/readyz").status_code == 200
                and client.get("/api/ready").status_code == 200
            ):
                return
        except httpx.HTTPError:
            pass
        if attempt + 1 < attempts:
            sleep(interval)
    raise RuntimeError("MCP and REST readiness timed out")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="aq-workspace:local-review")
    args = parser.parse_args()
    tag = "aq-review-" + uuid4().hex[:10]
    network, database, application = tag + "-net", tag + "-db", tag + "-app"
    network_created = False
    stage = "setup"

    def docker(*values):
        return subprocess.run(
            ["docker", *values], check=True, capture_output=True, text=True
        ).stdout.strip()

    try:
        with tempfile.TemporaryDirectory(prefix="aq-container-review-") as directory:
            env_path = Path(directory) / "synthetic.env"
            bootstrap_password = token_urlsafe(24)
            values = {
                "ENVIRONMENT": "test",
                "DATABASE_URL": f"postgresql+psycopg://aq_test@{database}/aq_synthetic",
                "JWT_SECRET": token_urlsafe(48),
                "AGENT_API_KEY": token_urlsafe(48),
                "OWNER_EMAIL": "owner@aq.review.test",
                "PUBLIC_APP_URL": "https://aq.review.test",
                "AUTH0_CALLBACK_URL": "https://aq.review.test/api/auth/oauth/callback",
                "ALLOWED_HOSTS": "aq.review.test,localhost,127.0.0.1",
                "CORS_ORIGINS": "https://aq.review.test",
                "API_URL": "http://127.0.0.1:8000",
                "MCP_AUTH_MODE": "oauth",
                "MCP_RESOURCE_URL": "https://aq.review.test/mcp",
                "MCP_OAUTH_TUNNEL_ID": "",
                "MCP_OAUTH_ISSUER": "https://issuer.example/",
                "MCP_OAUTH_JWKS_URL": "https://issuer.example/jwks",
                "MCP_OAUTH_CLIENT_ID": "synthetic-client",
                "MCP_OAUTH_SUBJECT": "auth0|synthetic-owner",
                "PORT": "10000",
            }

            def write_env():
                env_path.write_text(
                    "\n".join(f"{k}={v}" for k, v in values.items()) + "\n"
                )
                os.chmod(env_path, 0o600)

            write_env()
            docker("network", "create", network)
            network_created = True
            docker(
                "run",
                "-d",
                "--rm",
                "--name",
                database,
                "--network",
                network,
                "-e",
                "POSTGRES_USER=aq_test",
                "-e",
                "POSTGRES_DB=aq_synthetic",
                "-e",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                "postgres:17",
            )
            stage = "database_ready"
            for _ in range(60):
                try:
                    docker(
                        "exec",
                        database,
                        "pg_isready",
                        "-U",
                        "aq_test",
                        "-d",
                        "aq_synthetic",
                    )
                    break
                except subprocess.CalledProcessError:
                    sleep(0.5)
            else:
                raise RuntimeError("Database startup timed out")

            def task(*command):
                return docker(
                    "run",
                    "--rm",
                    "--network",
                    network,
                    "--env-file",
                    str(env_path),
                    "--entrypoint",
                    "python",
                    args.image,
                    *command,
                )

            stage = "migrations_and_bootstrap"
            task("-m", "alembic", "upgrade", "head")
            task("-m", "alembic", "check")
            values["BOOTSTRAP_OWNER_EMAIL"] = values["OWNER_EMAIL"]
            values["BOOTSTRAP_OWNER_PASSWORD"] = bootstrap_password
            write_env()
            task("-m", "app.bootstrap")
            values.pop("BOOTSTRAP_OWNER_EMAIL")
            values.pop("BOOTSTRAP_OWNER_PASSWORD")
            write_env()
            values["MCP_OAUTH_OWNER_ID"] = task(
                "-c",
                "from app.db import SessionLocal; from app.models import User; from sqlalchemy import select; db=SessionLocal(); print(db.scalar(select(User.id))); db.close()",
            )
            task(
                "-c",
                "from app.db import SessionLocal; from app.models import User, OAuthIdentity; from sqlalchemy import select; import os; db=SessionLocal(); user=db.scalar(select(User)); db.add(OAuthIdentity(user_id=user.id,issuer=os.environ['MCP_OAUTH_ISSUER'],subject=os.environ['MCP_OAUTH_SUBJECT'])); db.commit(); db.close()",
            )
            values["ENVIRONMENT"] = "production"
            write_env()
            docker(
                "run",
                "-d",
                "--name",
                application,
                "--network",
                network,
                "--env-file",
                str(env_path),
                "-p",
                "127.0.0.1::10000",
                args.image,
            )
            port = docker("port", application, "10000/tcp").rsplit(":", 1)[1]
            with httpx.Client(
                base_url="http://127.0.0.1:" + port,
                headers={"Host": "aq.review.test"},
                trust_env=False,
                timeout=10,
            ) as client:
                stage = "production_ready"
                wait_for_ready(client)
                assert client.get("/api/ready").status_code == 200
                stage = "static_routing_and_headers"
                page = client.get("/projects/deep-link")
                assert page.status_code == 200 and 'id="root"' in page.text
                for header in (
                    "content-security-policy",
                    "strict-transport-security",
                    "x-content-type-options",
                ):
                    assert header in page.headers
                assert client.get("/aetherqore-logo.png").status_code == 200
                assert (
                    client.get(
                        "/api/health", headers={"Host": "untrusted.example"}
                    ).status_code
                    == 400
                )
                stage = "unauthorized_and_discovery"
                assert client.get("/api/records/projects").status_code == 401
                rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
                challenge = client.post(
                    "/mcp",
                    json=rpc,
                    headers={"Accept": "application/json, text/event-stream"},
                )
                assert (
                    challenge.status_code == 401
                    and "resource_metadata="
                    in challenge.headers.get("www-authenticate", "")
                )
                metadata = client.get(
                    "/.well-known/oauth-protected-resource/mcp"
                ).json()
                assert metadata["resource"] == values["MCP_RESOURCE_URL"] and metadata[
                    "scopes_supported"
                ] == ["aq:agent"]
                stage = "owner_and_agent_boundaries"
                login = client.post(
                    "/api/auth/login",
                    json={
                        "email": values["OWNER_EMAIL"],
                        "password": bootstrap_password,
                    },
                )
                assert login.status_code == 200
                owner = {"Authorization": "Bearer " + login.json()["access_token"]}
                agent = {"Authorization": "Bearer " + values["AGENT_API_KEY"]}
                assert (
                    client.post(
                        "/api/records/projects", headers=agent, json={"name": "Denied"}
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/proposals/missing/approved", headers=agent
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/mcp",
                        json=rpc,
                        headers={
                            **owner,
                            "Accept": "application/json, text/event-stream",
                        },
                    ).status_code
                    == 401
                )
                project = client.post(
                    "/api/records/projects",
                    headers=owner,
                    json={"name": "Synthetic container project"},
                ).json()
                stage = "synthetic_owner_review_workflow"
                payload = {
                    "request_key": "container-synthetic-retry",
                    "explanation": "Synthetic container validation only",
                    "operations": [
                        {
                            "kind": "projects",
                            "action": "update",
                            "record_id": project["id"],
                            "expected_version": 1,
                            "data": {
                                **project["data"],
                                "name": "Synthetic reviewed project",
                            },
                        }
                    ],
                }
                proposal = client.post(
                    "/api/proposals", headers=agent, json=payload
                ).json()
                assert proposal["status"] == "pending"
                assert (
                    client.get(
                        "/api/records/projects/" + project["id"], headers=owner
                    ).json()["version"]
                    == 1
                )
                assert (
                    client.post("/api/proposals", headers=agent, json=payload).json()[
                        "id"
                    ]
                    == proposal["id"]
                )
                decision = client.post(
                    "/api/proposals/" + proposal["id"] + "/approved", headers=owner
                )
                assert decision.status_code == 200
                saved = client.get(
                    "/api/records/projects/" + project["id"], headers=owner
                ).json()
                assert (
                    saved["version"] == 2
                    and saved["data"]["name"] == "Synthetic reviewed project"
                )
                settings_response = client.get("/api/workspace/settings", headers=owner)
                assert settings_response.status_code == 200
                integration = settings_response.json()["integration"]
                # REST workflow success is NOT OAuth MCP/ChatGPT verification.
                assert integration["status"] == "configured"
                assert integration["last_authenticated_request_at"] is None
                assert integration["last_successful_verification_at"] is None
                assert (
                    client.get("/api/workspace/settings", headers=agent).status_code
                    == 403
                )
                stage = "restart_persistence"
                docker("restart", "--time", "25", application)
                # Docker can allocate a different ephemeral host port on restart.
                port = docker("port", application, "10000/tcp").rsplit(":", 1)[1]
                client.base_url = "http://127.0.0.1:" + port
                wait_for_ready(client)
                persisted = client.get(
                    "/api/records/projects/" + project["id"], headers=owner
                )
                assert persisted.status_code == 200, (
                    f"Persistence read failed (HTTP {persisted.status_code})"
                )
                assert "application/json" in persisted.headers.get(
                    "content-type", ""
                ), "Persistence read returned a non-JSON response"
                assert persisted.json() == saved
                stage = "logout_replay_rejected"
                assert client.post("/api/auth/logout", headers=owner).status_code == 200
                assert client.get("/api/auth/me", headers=owner).status_code == 401
            # Scan captured access logs for generated credentials, without echoing them.
            logs = subprocess.run(
                ["docker", "logs", application],
                check=True,
                capture_output=True,
                text=True,
            )
            output = logs.stdout + logs.stderr
            assert all(
                v not in output
                for k, v in values.items()
                if k in ("JWT_SECRET", "AGENT_API_KEY")
            )
            assert bootstrap_password not in output
            print(
                json.dumps(
                    {
                        "result": "passed",
                        "postgres": "17",
                        "checks": [
                            "production_startup",
                            "migration",
                            "static_headers_and_spa",
                            "unauthenticated_rejection",
                            "discovery",
                            "owner_login",
                            "agent_boundaries",
                            "synthetic_approval_and_retry",
                            "restart_persistence",
                            "logout_replay",
                            "credential_log_check",
                        ],
                        "chatgpt_verified": False,
                    }
                )
            )
    except Exception as error:
        logs = subprocess.run(
            ["docker", "logs", application], capture_output=True, text=True
        )
        safe_log = logs.stdout + logs.stderr
        for value in values.values() if "values" in locals() else []:
            if value and len(value) > 12:
                safe_log = safe_log.replace(value, "[redacted]")
        import re

        safe_log = re.sub(r"Bearer [^\s\"]+", "Bearer [redacted]", safe_log)
        log_path = Path(tempfile.gettempdir()) / "aq-container-review-last.log"
        log_path.write_text(safe_log)
        os.chmod(log_path, 0o600)
        raise SystemExit(
            f"Local container verification failed at {stage} ({type(error).__name__}); no secrets printed"
        ) from None
    finally:
        for name in (application, database):
            subprocess.run(
                ["docker", "rm", "-f", name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if network_created:
            subprocess.run(
                ["docker", "network", "rm", network],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


if __name__ == "__main__":
    main()

"""Safe discovery diagnostics. No OAuth secrets, tokens or response bodies logged.

Example: python scripts/check_mcp.py https://AQ_HOST/mcp
Optional --authenticated prompts locally for an access token and tests initialize
and tools/list only. This is NOT the ChatGPT acceptance test.
"""

import argparse
from getpass import getpass
import json
from urllib.parse import urlsplit
import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--authenticated", action="store_true")
    args = parser.parse_args()
    url = urlsplit(args.url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.query
        or url.fragment
        or url.path != "/mcp"
    ):
        parser.error(
            "Use the public HTTPS MCP URL without credentials or query parameters"
        )
    headers = {"Accept": "application/json, text/event-stream"}

    def emit(stage, **values):
        print(json.dumps({"stage": stage, **values}))

    with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
        probe = client.post(
            args.url,
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        emit(
            "unauthenticated_mcp",
            status=probe.status_code,
            challenged="resource_metadata="
            in probe.headers.get("www-authenticate", ""),
        )
        metadata = client.get(
            f"https://{url.netloc}/.well-known/oauth-protected-resource/mcp"
        )
        metadata.raise_for_status()
        data = metadata.json()
        emit(
            "resource_metadata",
            status=metadata.status_code,
            resource_matches=data.get("resource") == args.url,
            agent_scope="aq:agent" in data.get("scopes_supported", []),
        )
        issuer = data["authorization_servers"][0]
        # Auth0 uses origin-root OIDC discovery. Do not follow arbitrary redirects.
        auth = urlsplit(issuer)
        if auth.scheme != "https" or auth.username or auth.query or auth.fragment:
            raise ValueError("Invalid issuer metadata")
        discovery = client.get(issuer.rstrip("/") + "/.well-known/openid-configuration")
        discovery.raise_for_status()
        discovered = discovery.json()
        emit(
            "issuer_discovery",
            status=discovery.status_code,
            issuer_matches=discovered.get("issuer") == issuer,
            s256="S256" in discovered.get("code_challenge_methods_supported", []),
            confidential_post="client_secret_post"
            in discovered.get("token_endpoint_auth_methods_supported", []),
        )
        if args.authenticated:
            headers["Authorization"] = "Bearer " + getpass(
                "Auth0 access token (hidden, never stored): "
            )
            for method, params in [
                (
                    "initialize",
                    {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "aq-diagnostic", "version": "1"},
                    },
                ),
                ("tools/list", {}),
            ]:
                r = client.post(
                    args.url,
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": params,
                    },
                )
                names = (
                    [t["name"] for t in r.json().get("result", {}).get("tools", [])]
                    if r.status_code == 200
                    else []
                )
                emit(method, status=r.status_code, tool_names=names)
        emit(
            "external_oauth_stages",
            status="requires_ChatGPT_and_Auth0_logs",
            stages=["authorization_launch", "callback", "token_exchange"],
        )


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, ValueError, KeyError):
        raise SystemExit(
            "Diagnostic failed; inspect HTTP status, DNS, TLS and configured metadata locally. No credentials or bodies were printed."
        ) from None

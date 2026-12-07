"""Bounded GitHub HTTPS calls. Never expose provider bodies, credentials or URLs in errors."""

import time

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .config import settings


class ProviderError(Exception):
    def __init__(self, category, retry_after=60):
        self.category, self.retry_after = category, min(max(int(retry_after), 1), 3600)


def ready():
    c = settings()
    return c.github_enabled and all(
        (
            c.github_app_id,
            c.github_client_id,
            c.github_client_secret.get_secret_value(),
            c.github_private_key.get_secret_value(),
            c.github_webhook_secret.get_secret_value(),
            c.github_token_key.get_secret_value(),
        )
    )


def cipher():
    return Fernet(settings().github_token_key.get_secret_value().encode())


def encrypt(value):
    return cipher().encrypt(value.encode()).decode()


def decrypt(value):
    try:
        return cipher().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError, UnicodeError):
        raise ProviderError("credential_unavailable") from None


def call(method, path, token, data=None, oauth=False):
    # Every path is constructed from validated numeric IDs or GitHub-verified names.
    origin = "https://github.com" if oauth else "https://api.github.com"
    try:
        with httpx.Client(
            timeout=10, trust_env=False, follow_redirects=False
        ) as client:
            response = client.request(
                method,
                origin + path,
                headers={
                    **({"Authorization": "Bearer " + token} if token else {}),
                    "Accept": "application/json"
                    if oauth
                    else "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2026-03-10",
                },
                json=data,
            )
    except (httpx.TimeoutException, httpx.TransportError):
        raise ProviderError(
            "transport_uncertain" if method == "POST" else "transport_unavailable"
        ) from None
    secondary = False
    if response.status_code == 403:
        try:
            secondary = "rate limit" in str(response.json().get("message", "")).lower()
        except (ValueError, AttributeError):
            pass
    if (
        secondary
        or response.status_code == 429
        or (
            response.status_code == 403
            and (
                response.headers.get("x-ratelimit-remaining") == "0"
                or response.headers.get("retry-after")
            )
        )
    ):
        try:
            delay = int(response.headers.get("retry-after", "0")) or max(
                1,
                int(response.headers.get("x-ratelimit-reset", "0")) - int(time.time()),
            )
        except ValueError:
            delay = 60
        raise ProviderError("rate_limited", delay)
    if response.status_code >= 500:
        raise ProviderError(
            "transport_uncertain" if method == "POST" else "provider_unavailable"
        )
    if response.is_error or response.is_redirect:
        raise ProviderError(
            "access_denied"
            if response.status_code in (401, 403, 404)
            else "request_rejected"
        )
    try:
        return response.json()
    except ValueError:
        raise ProviderError(
            "response_uncertain" if method == "POST" else "invalid_response"
        ) from None


def pages(path, token, limit=10):
    output = []
    for page in range(1, limit + 1):
        data = call(
            "GET",
            path + ("&" if "?" in path else "?") + f"per_page=100&page={page}",
            token,
        )
        rows = data if isinstance(data, list) else data.get("repositories", [])
        output.extend(rows)
        if len(rows) < 100:
            return output
    raise ProviderError("pagination_limit")


def installation_token(installation_id, repository_id):
    c = settings()
    timestamp = int(time.time())
    try:
        token = jwt.encode(
            {"iat": timestamp - 30, "exp": timestamp + 300, "iss": c.github_app_id},
            c.github_private_key.get_secret_value().replace("\\n", "\n"),
            algorithm="RS256",
        )
    except (ValueError, TypeError, jwt.PyJWTError):
        raise ProviderError("app_key_invalid") from None
    result = call(
        "POST",
        f"/app/installations/{installation_id}/access_tokens",
        token,
        {
            "repository_ids": [int(repository_id)],
            "permissions": {
                "metadata": "read",
                "issues": "write",
                "pull_requests": "read",
                "actions": "read",
                "checks": "read",
                "statuses": "read",
            },
        },
    )
    if not result.get("token"):
        raise ProviderError("installation_unavailable")
    return result["token"]


def provider_http(error):
    raise HTTPException(
        429 if error.category == "rate_limited" else 503,
        "GitHub: " + error.category,
        headers={"Retry-After": str(error.retry_after)},
    ) from None

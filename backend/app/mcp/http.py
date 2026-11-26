"""Standalone MCP-only HTTP service. AQ REST stays on its private listener."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from re import fullmatch
from secrets import compare_digest
from typing import Literal
from urllib.parse import SplitResult, urlsplit

import anyio
import jwt
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser

from app.config import settings
from app.operations import OperationalMiddleware, readiness
from app.integration import binding_id, observe
from .server import create_server

AGENT_SCOPE = "aq:agent"
rejection_category = ContextVar("aq_oauth_rejection", default=None)
auth_log = logging.getLogger("aq.http")


class OAuthRejection(Exception):
    """Fixed diagnostic category only; never contains a claim or credential."""


class OAuthRejectionDiagnostics:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") != "/mcp":
            return await self.app(scope, receive, send)
        context = rejection_category.set(None)
        auth = next(
            (v for k, v in scope.get("headers", []) if k.lower() == b"authorization"),
            None,
        )
        initial = (
            "credentials_absent"
            if not auth
            else "authorization_scheme_invalid"
            if not auth.lower().startswith(b"bearer ")
            else "bearer_empty"
            if not auth[7:].strip()
            else None
        )
        try:

            async def output(message):
                if message["type"] == "http.response.start" and message["status"] in (
                    401,
                    403,
                ):
                    request_id = next(
                        (
                            v.decode("ascii", "replace")
                            for k, v in message.get("headers", [])
                            if k.lower() == b"x-request-id"
                        ),
                        None,
                    )
                    auth_log.info(
                        json.dumps(
                            {
                                "event": "oauth_rejection",
                                "at": datetime.now(timezone.utc).isoformat(),
                                "request_id": request_id,
                                "status": message["status"],
                                "credentials_present": bool(
                                    auth
                                    and auth.lower().startswith(b"bearer ")
                                    and auth[7:].strip()
                                ),
                                "category": initial
                                or rejection_category.get()
                                or "authorization_denied",
                            }
                        )
                    )
                await send(message)

            await self.app(scope, receive, output)
        finally:
            rejection_category.reset(context)


class HttpSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MCP_", env_file=".env", extra="ignore"
    )

    auth_mode: Literal["tunnel", "oauth"] = "tunnel"
    tunnel_token: SecretStr | None = None
    resource_url: str = ""
    oauth_issuer: str = ""
    oauth_jwks_url: str = ""
    oauth_subject: str = ""
    oauth_client_id: str = ""
    oauth_owner_id: str = ""
    oauth_tunnel_id: str = ""


class TunnelVerifier(TokenVerifier):
    def __init__(self, token: str):
        self.token = token.encode("ascii")

    async def verify_token(self, token: str) -> AccessToken | None:
        if compare_digest(token.encode("utf-8"), self.token):
            return AccessToken(token=token, client_id="aq-tunnel", scopes=[AGENT_SCOPE])
        return None


class OAuthVerifier(TokenVerifier):
    def __init__(self, config: HttpSettings, audience: str, owner_email: str):
        self.config = config
        self.audience = audience
        self.owner_email = owner_email
        self.keys = jwt.PyJWKClient(config.oauth_jwks_url, timeout=5)
        # Unknown key IDs can require a JWKS refresh. Bound the concurrent lookups.
        self.key_lookups = anyio.CapacityLimiter(4)

    def owner_token_claims(self, token: str) -> dict | None:
        from app.db import SessionLocal
        from app.models import User, OAuthIdentity
        from app import access
        from sqlalchemy import select

        if jwt.get_unverified_header(token).get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError("Expected RS256")
        key = self.keys.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=self.config.oauth_issuer,
            audience=self.audience,
            options={"require": ["iss", "aud", "exp", "sub", "scope"]},
        )
        client_claims = [claims[key] for key in ("azp", "client_id") if key in claims]
        if not isinstance(claims["sub"], str) or not isinstance(claims["scope"], str):
            raise OAuthRejection("claims_invalid")
        if not client_claims or any(
            client != self.config.oauth_client_id for client in client_claims
        ):
            raise OAuthRejection("client_mismatch")
        with SessionLocal() as db:
            linked = db.scalar(
                select(OAuthIdentity).where(
                    OAuthIdentity.issuer == self.config.oauth_issuer,
                    OAuthIdentity.subject == claims["sub"],
                )
            )
            if not linked:
                raise OAuthRejection("identity_unlinked")
            if not linked.enabled:
                raise OAuthRejection("identity_disabled")
            user = db.get(User, linked.user_id)
            if not user or not user.email_verified:
                raise OAuthRejection("account_missing_or_unverified")
            try:
                principal = access.principal_for(db, user.id, True, linked.id)
            except Exception as error:
                from fastapi import HTTPException

                if isinstance(error, HTTPException):
                    raise OAuthRejection("membership_or_agent_access_denied") from None
                raise
            claims["aq_user_id"], claims["aq_identity_id"], claims["aq_epoch"] = (
                user.id,
                linked.id,
                principal.epoch,
            )
        return claims

    async def verify_token(self, token: str) -> AccessToken | None:
        if len(token) > 16384:
            rejection_category.set("token_too_large")
            return None
        try:
            claims = await anyio.to_thread.run_sync(
                self.owner_token_claims, token, limiter=self.key_lookups
            )
        except OAuthRejection as error:
            rejection_category.set(error.args[0])
            return None
        except (jwt.PyJWTError, TypeError, ValueError, OverflowError) as error:
            category = next(
                (
                    name
                    for cls, name in (
                        (jwt.ExpiredSignatureError, "token_expired"),
                        (jwt.InvalidSignatureError, "signature_invalid"),
                        (jwt.InvalidIssuerError, "issuer_mismatch"),
                        (jwt.InvalidAudienceError, "audience_mismatch"),
                        (jwt.ImmatureSignatureError, "token_not_yet_valid"),
                        (jwt.MissingRequiredClaimError, "required_claim_missing"),
                        (jwt.InvalidAlgorithmError, "algorithm_invalid"),
                        (jwt.PyJWKClientError, "signing_key_unavailable"),
                    )
                    if isinstance(error, cls)
                ),
                "token_malformed",
            )
            rejection_category.set(category)
            return None
        if claims is None:
            return None
        if AGENT_SCOPE not in claims["scope"].split():
            rejection_category.set("scope_missing")
        return AccessToken(
            token=token,
            client_id=self.config.oauth_client_id,
            subject=claims["sub"],
            scopes=claims["scope"].split(),
            expires_at=int(claims["exp"]),
            claims={
                "iss": self.config.oauth_issuer,
                "aq_binding": binding_id(
                    self.config, claims["aq_user_id"], claims["aq_identity_id"]
                ),
                "aq_user_id": claims["aq_user_id"],
                "aq_identity_id": claims["aq_identity_id"],
                "aq_epoch": claims["aq_epoch"],
            },
        )


def https_url(value: str, name: str) -> SplitResult:
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or "?" in value
        or "#" in value
    ):
        raise ValueError(
            f"{name} must be an HTTPS URL without credentials, query, or fragment"
        )
    return url


def oauth_parameters(config: HttpSettings, aq_config, *, require_owner=False):
    if config.auth_mode != "oauth":
        raise ValueError("OAuth configuration required")
    resource = https_url(config.resource_url, "MCP_RESOURCE_URL")
    if resource.path != "/mcp":
        raise ValueError("MCP_RESOURCE_URL must end in /mcp")
    https_url(config.oauth_issuer, "MCP_OAUTH_ISSUER")
    https_url(config.oauth_jwks_url, "MCP_OAUTH_JWKS_URL")
    if urlsplit(config.oauth_jwks_url).netloc != urlsplit(config.oauth_issuer).netloc:
        raise ValueError("MCP OAuth issuer and JWKS must share the configured origin")
    if (
        aq_config.environment == "production"
        and not config.oauth_tunnel_id
        and resource.hostname in ("localhost", "127.0.0.1")
    ):
        raise ValueError("Direct production MCP requires a public HTTPS resource URL")
    for key in ("oauth_client_id",):
        if not getattr(config, key).strip():
            raise ValueError(f"MCP_{key.upper()} is required in OAuth mode")
    audience = config.resource_url
    if config.oauth_tunnel_id:
        if not fullmatch(
            r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}", config.oauth_tunnel_id
        ):
            raise ValueError("MCP_OAUTH_TUNNEL_ID is invalid")
        if resource.hostname != "127.0.0.1":
            raise ValueError("MCP_RESOURCE_URL must use 127.0.0.1 for tunnel OAuth")
        # Discovery is served on loopback. OpenAI rewrites the advertised
        # resource for the OAuth client to the connector-facing tunnel URL.
        audience = f"https://api.openai.com/v1/mcp/{config.oauth_tunnel_id}"
    return resource, audience


def create_app(config: HttpSettings | None = None) -> Starlette:
    config = config or HttpSettings()
    aq_config = settings()
    if aq_config.environment == "production" and config.auth_mode != "oauth":
        raise ValueError("Production MCP requires OAuth")
    if config.auth_mode == "tunnel":
        token = config.tunnel_token.get_secret_value() if config.tunnel_token else ""
        if (
            len(token) < 32
            or not token.isascii()
            or not all(c.isalnum() or c in "-_" for c in token)
            or token in {aq_config.agent_api_key, aq_config.jwt_secret}
        ):
            raise ValueError(
                "MCP_TUNNEL_TOKEN must be a separate URL-safe secret of at least 32 characters"
            )
        verifier = TunnelVerifier(token)
        auth = AuthSettings(
            issuer_url="http://127.0.0.1",
            resource_server_url=None,
            required_scopes=[AGENT_SCOPE],
        )
        hosts = ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    else:
        resource, audience = oauth_parameters(config, aq_config)
        verifier = OAuthVerifier(
            config, audience, aq_config.owner_email.strip().lower()
        )
        auth = AuthSettings(
            issuer_url=config.oauth_issuer,
            resource_server_url=config.resource_url,
            required_scopes=[AGENT_SCOPE],
            validate_token_resource=False,  # OAuthVerifier checks the exact configured audience.
        )
        hosts = [resource.netloc.lower()]
    app = create_server(
        auth=auth,
        token_verifier=verifier,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts),
    ).streamable_http_app()
    if config.auth_mode == "oauth":
        binding = binding_id(config)
        # This wrapper runs inside SDK authentication but outside the MCP
        # endpoint. Discovery/health/stdio/static-token traffic never qualifies.
        for route in app.routes:
            if getattr(route, "path", None) == "/mcp":
                route.app = IntegrationActivity(route.app, binding)

    async def live(request):
        return JSONResponse({"status": "ok"})

    async def ready(request):
        available = await anyio.to_thread.run_sync(readiness)
        return JSONResponse(
            {"status": "ready" if available else "unavailable"},
            status_code=200 if available else 503,
        )

    app.routes.extend([Route("/healthz", live), Route("/readyz", ready)])
    app.add_middleware(OperationalMiddleware, max_body_bytes=aq_config.max_body_bytes)
    if config.auth_mode == "oauth":
        app.add_middleware(OAuthRejectionDiagnostics)
    return app


class IntegrationActivity:
    def __init__(self, app, binding):
        self.app, self.binding = app, binding

    async def __call__(self, scope, receive, send):
        user = scope.get("user")
        if isinstance(user, AuthenticatedUser) and AGENT_SCOPE in user.scopes:
            claims = user.access_token.claims or {}
            binding = claims.get("aq_binding")
            if binding:
                await anyio.to_thread.run_sync(observe, binding)
        await self.app(scope, receive, send)

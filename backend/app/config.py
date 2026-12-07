from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    database_url: str = "sqlite:///./aq.db"
    jwt_secret: str = Field(min_length=32)
    agent_api_key: str = Field(min_length=32)
    owner_email: str = "owner@aetherqore.local"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    api_url: str = "http://127.0.0.1:8000"
    environment: Literal["development", "test", "production"] = "development"
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    session_seconds: int = Field(default=28800, ge=300, le=28800)
    max_body_bytes: int = Field(default=1048576, ge=1024, le=10485760)
    db_pool_size: int = Field(default=5, ge=1, le=20)
    public_app_url: str = "http://localhost:5173"
    mail_provider: Literal["none", "smtp", "brevo"] = "none"
    brevo_api_key: SecretStr = SecretStr("")
    brevo_daily_limit: int = Field(default=250, ge=1, le=300)
    mail_sender_name: str = "AetherQore Workspace"
    mail_from: str = ""
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    password_link_minutes: int = Field(default=30, ge=5, le=60)
    auth0_web_client_id: str = ""
    auth0_web_client_secret: str = ""
    auth0_callback_url: str = "http://localhost:8000/api/auth/oauth/callback"
    github_app_id: str = ""
    github_client_id: str = ""
    github_client_secret: SecretStr = SecretStr("")
    github_private_key: SecretStr = SecretStr("")
    github_webhook_secret: SecretStr = SecretStr("")
    github_token_key: SecretStr = SecretStr("")
    github_enabled: bool = False
    workspace_name: str = Field(
        default="AetherQore Workspace", min_length=1, max_length=120
    )

    @model_validator(mode="after")
    def production_settings(self):
        # Render's managed connection URLs use postgres://; SQLAlchemy requires
        # an explicit psycopg driver. Do not print the connection string.
        if self.database_url.startswith(("postgres://", "postgresql://")):
            self.database_url = (
                "postgresql+psycopg://" + self.database_url.split("://", 1)[1]
            )
        app = urlsplit(self.public_app_url)
        if (
            app.scheme not in ("http", "https")
            or not app.hostname
            or app.username
            or app.password
            or app.query
            or app.fragment
            or app.path not in ("", "/")
        ):
            raise ValueError(
                "PUBLIC_APP_URL must be a trusted application origin without credentials, path, query or fragment"
            )
        if self.jwt_secret == self.agent_api_key:
            raise ValueError("Signing and agent credentials must be different")
        if self.github_enabled:
            from cryptography.fernet import Fernet
            from cryptography.hazmat.primitives.serialization import (
                load_pem_private_key,
            )
            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

            try:
                Fernet(self.github_token_key.get_secret_value().encode())
                key = load_pem_private_key(
                    self.github_private_key.get_secret_value()
                    .replace("\\n", "\n")
                    .encode(),
                    password=None,
                )
                if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
                    raise ValueError()
                if (
                    not self.github_app_id.isdigit()
                    or not self.github_client_id
                    or not self.github_client_secret.get_secret_value()
                    or len(self.github_webhook_secret.get_secret_value()) < 32
                ):
                    raise ValueError()
            except Exception:
                raise ValueError(
                    "GitHub App configuration is incomplete or invalid"
                ) from None
        if self.environment == "production":
            for address in (self.public_app_url,):
                parsed = urlsplit(address)
                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or parsed.username
                    or parsed.query
                    or parsed.fragment
                ):
                    raise ValueError(
                        "Production app/callback URLs must be HTTPS without credentials, query or fragment"
                    )
            if not self.database_url.startswith("postgresql+psycopg://"):
                raise ValueError("Production requires PostgreSQL")
            # The prepared container keeps REST private. Prevent accidentally
            # forwarding the server-side agent credential to a public URL.
            if self.api_url != "http://127.0.0.1:8000":
                raise ValueError(
                    "Production API_URL must be the private loopback REST listener"
                )
            if self.owner_email.endswith((".local", ".example", "@example.com")):
                raise ValueError("Configure the real production owner email")
            for secret in (self.jwt_secret, self.agent_api_key):
                if (
                    len(secret) < 48
                    or len(set(secret)) < 16
                    or any(
                        x in secret.lower() for x in ("example", "change-me", "test-")
                    )
                ):
                    raise ValueError(
                        "Production requires separate randomly generated secrets of at least 48 characters"
                    )
            if not self.allowed_hosts or any(
                not x.strip() or "*" in x or x.strip() == "testserver"
                for x in self.allowed_hosts.split(",")
            ):
                raise ValueError("Set explicit production ALLOWED_HOSTS")
            for origin in self.cors_origins.split(","):
                parsed = urlsplit(origin.strip())
                if (
                    parsed.scheme != "https"
                    or not parsed.hostname
                    or parsed.path
                    or parsed.query
                    or parsed.fragment
                    or parsed.username
                ):
                    raise ValueError(
                        "Production CORS origins must be explicit HTTPS origins"
                    )
        return self


@lru_cache
def settings():
    return Settings()

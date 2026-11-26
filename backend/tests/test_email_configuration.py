import importlib.util
from pathlib import Path
import os
from dotenv import dotenv_values


def test_private_email_configuration_preserves_other_credentials(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "private_mail_config",
        Path(__file__).resolve().parents[2] / "scripts/configure_email.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    values = {
        "MAIL_PROVIDER": "smtp",
        "MAIL_FROM": "sender@example.test",
        "SMTP_HOST": "smtp.example.test",
        "SMTP_PORT": "587",
        "SMTP_SECURITY": "starttls",
        "SMTP_USERNAME": "synthetic-user",
        "SMTP_PASSWORD": "synthetic'quoted\\secret",
        "PUBLIC_APP_URL": "http://localhost:5173",
    }
    for key in values:
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / ".env"
    path.write_text(
        "# Preserve unrelated values\nJWT_SECRET='synthetic-original'\nOWNER_PASSWORD='synthetic-owner'\nMAIL_PROVIDER=none\n"
    )
    module.update_configuration(path, values)
    result = dotenv_values(path, interpolate=False)
    assert all(result[k] == v for k, v in values.items())
    assert (
        result["JWT_SECRET"] == "synthetic-original"
        and result["OWNER_PASSWORD"] == "synthetic-owner"
    )
    assert os.stat(path).st_mode & 0o777 == 0o600
    assert "# Preserve unrelated values" in path.read_text()


def test_brevo_configuration_preserves_native_mcp_and_smtp_credentials(
    tmp_path, monkeypatch
):
    spec = importlib.util.spec_from_file_location(
        "brevo_config",
        Path(__file__).resolve().parents[2] / "scripts/configure_email.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    values = {
        "MAIL_PROVIDER": "brevo",
        "MAIL_FROM": "verified@example.test",
        "PUBLIC_APP_URL": "http://localhost:5173",
        "BREVO_API_KEY": "synthetic-api-secret",
        "MAIL_SENDER_NAME": "AetherQore Workspace",
        "BREVO_DAILY_LIMIT": "250",
    }
    for key in values:
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / ".env"
    path.write_text(
        "OWNER_PASSWORD='keep-native'\nMCP_OAUTH_CLIENT_ID='keep-client'\nSMTP_PASSWORD='keep-private'\nMAIL_PROVIDER=none\n"
    )
    module.update_configuration(path, values)
    data = dotenv_values(path, interpolate=False)
    assert data["BREVO_API_KEY"] == "synthetic-api-secret"
    assert (
        data["OWNER_PASSWORD"] == "keep-native"
        and data["MCP_OAUTH_CLIENT_ID"] == "keep-client"
        and data["SMTP_PASSWORD"] == "keep-private"
    )
    assert os.stat(path).st_mode & 0o777 == 0o600

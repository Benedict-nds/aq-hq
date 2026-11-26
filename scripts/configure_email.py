#!/usr/bin/env python3
"""Private terminal-only email configuration. Never echoes passwords or sends mail."""

from getpass import getpass
import argparse
import io
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
COMMON = {"MAIL_PROVIDER", "MAIL_FROM", "PUBLIC_APP_URL"}
PROVIDER_FIELDS = {
    "smtp": {
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_SECURITY",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
    },
    "brevo": {"BREVO_API_KEY", "MAIL_SENDER_NAME", "BREVO_DAILY_LIMIT"},
}


def quote(value):
    if any(c in value for c in "\r\n\x00") or "${" in value:
        raise ValueError("Values must be single-line without control characters")
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def update_configuration(path, values):
    expected = COMMON | PROVIDER_FIELDS.get(values.get("MAIL_PROVIDER"), set())
    if set(values) != expected:
        raise ValueError("Only the complete email configuration may be updated")
    if not path.is_file() or path.is_symlink():
        raise ValueError("Use the existing regular private environment file")
    content = path.read_text()
    current = dotenv_values(stream=io.StringIO(content), interpolate=False)
    if any(k in os.environ and os.environ[k] != v for k, v in values.items()):
        raise ValueError(
            "Conflicting exported email variables exist; unset them locally before configuring"
        )
    lines = []
    seen = set()
    for line in content.splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=", line)
        key = match.group(1) if match else None
        if key in values:
            if key not in seen:
                lines.append(key + "=" + quote(values[key]))
                seen.add(key)
        else:
            lines.append(line)
    for key in sorted(values.keys() - seen):
        lines.append(key + "=" + quote(values[key]))
    result = "\n".join(lines) + "\n"
    parsed = dotenv_values(stream=io.StringIO(result), interpolate=False)
    if any(parsed.get(k) != v for k, v in values.items()):
        raise ValueError("Private configuration verification failed")
    if any(parsed.get(k) != v for k, v in current.items() if k not in values):
        raise ValueError("Unrelated configuration would change")
    descriptor, name = tempfile.mkstemp(prefix=".env.email-config-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            handle.write(result)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["gmail", "smtp", "brevo"], required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("Run directly in your local Terminal; do not pipe credentials")
    path = ROOT / "backend/.env"
    if not path.is_file():
        raise SystemExit("Configure the existing AQ application first")
    current = dotenv_values(path, interpolate=False)
    owner = current.get("OWNER_EMAIL", "")
    print(
        "This saves email configuration privately. It sends no email and does not change your AQ password."
    )
    if args.provider == "brevo":
        if (
            input(
                "Confirm Brevo is on Free, with no paid upgrade or purchase authorized (type yes): "
            )
            .strip()
            .lower()
            != "yes"
        ):
            raise SystemExit("Stop: verify the $0 Free plan in Brevo first.")
        if (
            input(
                "Confirm transactional sending is activated and your sender is verified/allowed by Brevo (type yes): "
            )
            .strip()
            .lower()
            != "yes"
        ):
            raise SystemExit(
                "Stop: resolve activation/sender requirements without purchasing a domain or plan."
            )
        sender = input("Exact sender email approved by Brevo: ").strip()
        name = (
            input("Sender name [AetherQore Workspace]: ").strip()
            or "AetherQore Workspace"
        )
        key = getpass("Restricted Brevo API key (hidden, not an SMTP key): ")
        app = input(
            f"Trusted AQ browser origin [{current.get('PUBLIC_APP_URL', 'http://localhost:5173')}]: "
        ).strip() or current.get("PUBLIC_APP_URL", "http://localhost:5173")
        parsed = urlsplit(app)
        if (
            not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", sender)
            or not key
            or not name
            or len(name) > 120
        ):
            raise SystemExit("Use an approved sender, name and API key")
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
            or (current.get("ENVIRONMENT") == "production" and parsed.scheme != "https")
        ):
            raise SystemExit(
                "Use the trusted application origin; production requires HTTPS"
            )
        try:
            update_configuration(
                path,
                {
                    "MAIL_PROVIDER": "brevo",
                    "MAIL_FROM": sender,
                    "PUBLIC_APP_URL": app.rstrip("/"),
                    "BREVO_API_KEY": key,
                    "MAIL_SENDER_NAME": name,
                    "BREVO_DAILY_LIMIT": "250",
                },
            )
        except Exception:
            raise SystemExit(
                "Email configuration was not saved; check private settings locally."
            ) from None
        print(
            "Brevo settings saved privately. No email was sent and no account/plan was changed. Restart AQ before the authorized inbox test."
        )
        return
    if args.provider == "gmail":
        username = input(f"Gmail sender address [{owner}]: ").strip() or owner
        sender = username
        host = "smtp.gmail.com"
        port = "587"
        security = "starttls"
        print(
            "Use a Google app password for AQ SMTP, not your Google account password or an AQ password."
        )
        password = getpass("Google app password (hidden): ").replace(" ", "")
        if len(password) != 16:
            raise SystemExit("Google app passwords must contain 16 characters")
    else:
        host = input("Provider SMTP host: ").strip()
        port = input("Provider SMTP port [587]: ").strip() or "587"
        security = input("TLS mode (starttls/ssl) [starttls]: ").strip() or "starttls"
        sender = input("Provider-authorized sender email: ").strip()
        username = input("SMTP authentication username: ").strip()
        password = getpass("SMTP password / provider SMTP key (hidden): ")
    app = input(
        f"Trusted AQ browser origin [{current.get('PUBLIC_APP_URL', 'http://localhost:5173')}]: "
    ).strip() or current.get("PUBLIC_APP_URL", "http://localhost:5173")
    origin = urlsplit(app)
    if (
        origin.scheme not in ("https", "http")
        or not origin.hostname
        or origin.username
        or origin.query
        or origin.fragment
        or origin.path not in ("", "/")
    ):
        raise SystemExit(
            "Use a trusted application origin without path, credentials, query or fragment"
        )
    if current.get("ENVIRONMENT") == "production" and origin.scheme != "https":
        raise SystemExit("Production requires HTTPS")
    if (
        not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", sender)
        or not host
        or not username
        or not password
    ):
        raise SystemExit("Sender, host, username and password are required")
    if (
        security not in ("starttls", "ssl")
        or not port.isdigit()
        or not 1 <= int(port) <= 65535
    ):
        raise SystemExit("Use the provider TLS mode and a valid port")
    try:
        update_configuration(
            path,
            {
                "MAIL_PROVIDER": "smtp",
                "MAIL_FROM": sender,
                "SMTP_HOST": host,
                "SMTP_PORT": port,
                "SMTP_SECURITY": security,
                "SMTP_USERNAME": username,
                "SMTP_PASSWORD": password,
                "PUBLIC_APP_URL": app.rstrip("/"),
            },
        )
    except Exception:
        raise SystemExit(
            "Configuration was not saved. Check the private file and exported variable conflicts locally."
        ) from None
    print(
        "Email settings saved with private file permissions. No email was sent. Restart AQ to load them, then perform the real mailbox reset test."
    )


if __name__ == "__main__":
    main()

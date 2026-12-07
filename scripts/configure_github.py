#!/usr/bin/env python3
"""Terminal-only local GitHub App configuration; no network calls or secret output."""

from getpass import getpass
import io
import os
from pathlib import Path
import re
import sys
import tempfile
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "GITHUB_ENABLED",
    "GITHUB_APP_ID",
    "GITHUB_CLIENT_ID",
    "GITHUB_CLIENT_SECRET",
    "GITHUB_PRIVATE_KEY",
    "GITHUB_WEBHOOK_SECRET",
    "GITHUB_TOKEN_KEY",
}


def save(path, values):
    if set(values) != FIELDS or not path.is_file() or path.is_symlink():
        raise ValueError(
            "Use the existing private environment file and complete GitHub configuration"
        )
    current = dotenv_values(path, interpolate=False)
    if any(k in os.environ and os.environ[k] != v for k, v in values.items()):
        raise ValueError(
            "Unset conflicting exported GitHub variables before configuring"
        )

    def quote(v):
        if any(c in v for c in "\r\n\x00") or "${" in v:
            raise ValueError("Invalid configuration value")
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"

    lines = []
    for line in path.read_text().splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z_0-9]*)\s*=", line)
        if not m or m[1] not in FIELDS:
            lines.append(line)
    lines += [k + "=" + quote(v) for k, v in sorted(values.items())]
    content = "\n".join(lines) + "\n"
    parsed = dotenv_values(stream=io.StringIO(content), interpolate=False)
    if any(parsed.get(k) != v for k, v in values.items()) or any(
        parsed.get(k) != v for k, v in current.items() if k not in FIELDS
    ):
        raise ValueError("Private configuration verification failed")
    fd, name = tempfile.mkstemp(prefix=".env.github-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    if not sys.stdin.isatty():
        raise SystemExit(
            "Run directly in your private local Terminal; never pipe credentials"
        )
    path = ROOT / "backend/.env"
    old = dotenv_values(path, interpolate=False)
    app_id = input("GitHub App numeric ID: ").strip()
    client_id = input("GitHub App client ID: ").strip()
    client_secret = getpass("GitHub App client secret (hidden): ")
    key_path = Path(
        input("Path to downloaded private PEM key (not copied into source): ").strip()
    ).expanduser()
    pem = key_path.read_text()
    key = load_pem_private_key(pem.encode(), password=None)
    webhook_secret = getpass("Webhook secret, at least 32 characters (hidden): ")
    if (
        not isinstance(key, RSAPrivateKey)
        or key.key_size < 2048
        or not app_id.isdigit()
        or not client_id
        or not client_secret
        or len(webhook_secret) < 32
    ):
        raise ValueError("Incomplete or invalid GitHub configuration")
    # Preserve the encryption key on reconfiguration; replacing it invalidates linked tokens.
    encryption = old.get("GITHUB_TOKEN_KEY") or Fernet.generate_key().decode()
    Fernet(encryption.encode())
    save(
        path,
        {
            "GITHUB_ENABLED": "true",
            "GITHUB_APP_ID": app_id,
            "GITHUB_CLIENT_ID": client_id,
            "GITHUB_CLIENT_SECRET": client_secret,
            "GITHUB_PRIVATE_KEY": pem.replace("\n", "\\n"),
            "GITHUB_WEBHOOK_SECRET": webhook_secret,
            "GITHUB_TOKEN_KEY": encryption,
        },
    )
    print(
        "GitHub configuration saved privately. No GitHub resources changed. Restart AQ after reviewing the setup guide."
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError):
        raise SystemExit(
            "GitHub configuration was not saved. Check the private inputs and environment file."
        ) from None

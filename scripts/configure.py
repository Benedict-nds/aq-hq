#!/usr/bin/env python3
"""Generate local-only credentials without printing them or overwriting files."""

from pathlib import Path
from secrets import token_urlsafe
import argparse
import getpass

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--email", default="owner@aetherqore.local")
args = parser.parse_args()
path = root / "backend" / ".env"
if path.exists():
    raise SystemExit(
        "backend/.env already exists; edit it directly to change configuration."
    )
password = getpass.getpass("Choose an owner password (at least 12 characters): ")
if len(password) < 12 or "\n" in password or "\r" in password or "'" in password:
    raise SystemExit(
        "Use at least 12 characters, without single quotes or line breaks."
    )
email = args.email.strip().lower()
if "@" not in email or any(c in email for c in "\n\r' "):
    raise SystemExit("Enter a valid owner email.")
content = f"DATABASE_URL=sqlite:///./aq.db\nJWT_SECRET={token_urlsafe(48)}\nAGENT_API_KEY={token_urlsafe(48)}\nOWNER_EMAIL='{email}'\nOWNER_PASSWORD='{password}'\nAPI_URL=http://127.0.0.1:8000\n"
with path.open("x") as f:
    f.write(content)
path.chmod(0o600)
print("Created backend/.env with private local credentials.")

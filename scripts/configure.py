#!/usr/bin/env python3
"""Generate local-only credentials without printing them or overwriting files."""

from pathlib import Path
from secrets import token_urlsafe
import argparse
import os

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--email", default="owner@aetherqore.local")
args = parser.parse_args()
path = root / "backend" / ".env"
if path.exists():
    raise SystemExit(
        "backend/.env already exists; edit it directly to change configuration."
    )
email = args.email.strip().lower()
if "@" not in email or any(c in email for c in "\n\r' "):
    raise SystemExit("Enter a valid owner email.")
content = f"DATABASE_URL=sqlite:///./aq.db\nJWT_SECRET={token_urlsafe(48)}\nAGENT_API_KEY={token_urlsafe(48)}\nOWNER_EMAIL='{email}'\nAPI_URL=http://127.0.0.1:8000\n"
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
    f.write(content)
print(
    "Created private runtime configuration. Run migrations, then app.bootstrap to choose the initial owner password privately."
)

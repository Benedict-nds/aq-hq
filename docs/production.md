# Render Free + Neon: owner-operated deployment

Prepared locally only. Do not apply the Blueprint, connect to Neon, import data, deploy or push until the owner supplies private configuration and explicitly chooses **fresh installation** or **import existing AQ data**. This runbook does not authorize those actions. The existing local AQ data and verified tunnel remain unchanged.

## Architecture and Free limits

`Dockerfile` builds React/Vite, installs locked Python runtime dependencies and runs as a non-root user. nginx serves the frontend and proxies `/api` to REST at `127.0.0.1:8000` and `/mcp` plus discovery to OAuth MCP at `127.0.0.1:8765`. `deploy/start.py` substitutes Render's `PORT` (default 10000) into nginx's all-interface IPv4 listener, supervises all children and drains on SIGTERM. Keep Render's Docker Command blank to use the image CMD. No startup migrations, table creation or owner creation occur.

Use one **Free Docker web service**, health-check path **`/readyz`**. It checks database connectivity and schema revision `0009`; `/healthz` is liveness only. `render.yaml` has no Render database and no pre-deploy command. Supply Neon `DATABASE_URL` privately; never apply the old paid database Blueprint. Auto-deploy is off. Choose a Render region near the selected Neon region.

Render Free sleeps after 15 idle minutes, can restart at any time and has no persistent disk, dashboard/SSH shell, one-off jobs or paid pre-deploy feature. Cold starts can delay or time out MCP calls. Store all records in Neon, never local SQLite. Free allowances are not an uptime guarantee; monitor the provider's quotas, do not authorize paid upgrades automatically. SMTP ports 25/465/587 are blocked on Free: use the existing **Brevo HTTPS API**, not SMTP. Brevo sender/account activation and actual delivery must be confirmed separately.

## Private configuration

Keep filled files outside the repository with mode 600, for example `/private/tmp/aq-runtime.env`, `/private/tmp/aq-migration.env`, `/private/tmp/aq-bootstrap.env`, and `/private/tmp/aq-import.env`. These are **example private paths**, not files created by this task. Never put secrets in shell history, command-line values, Git, Docker build arguments, frontend variables, logs or the image. `.gitignore` and `.dockerignore` exclude filled env files, databases, backups and keys. Examples contain placeholders only. Use your password manager and host secret UI.

Runtime environment names are listed in `deploy/production.env.example` and `render.yaml`:

| Names | Values/purpose |
|---|---|
| `ENVIRONMENT` | `production` |
| `DATABASE_URL` | Privately supplied Neon URL, SQLAlchemy `postgresql+psycopg://` scheme. Preserve `sslmode=require&channel_binding=require` from Neon; do not disable TLS. |
| `JWT_SECRET`, `AGENT_API_KEY` | Independent CSPRNG-generated URL-safe secrets, at least 48 characters each. Never reuse local secrets. |
| `OWNER_EMAIL` | Existing/fresh owner identifier used by legacy local-agent routing; it is not a login password or an OAuth link. |
| `WORKSPACE_NAME` | Workspace display name. Imported database workspace data is preserved. |
| `PUBLIC_APP_URL`, `CORS_ORIGINS` | Exact public HTTPS origin, e.g. `https://YOUR_HOST.onrender.com`; no path or trailing slash. |
| `ALLOWED_HOSTS` | `YOUR_HOST.onrender.com,127.0.0.1,localhost`; no wildcard. |
| `API_URL` | `http://127.0.0.1:8000` only. |
| `DB_POOL_SIZE` | Suggested starting value `2` per Python process; observe Neon connection/memory usage. |
| `MCP_AUTH_MODE` | `oauth` |
| `MCP_RESOURCE_URL` | Exact hosted resource `https://YOUR_HOST.onrender.com/mcp` |
| `MCP_OAUTH_TUNNEL_ID` | Empty for direct hosted HTTPS. |
| `MCP_OAUTH_ISSUER`, `MCP_OAUTH_JWKS_URL`, `MCP_OAUTH_CLIENT_ID` | Exact reviewed issuer, its JWKS URL and hosted ChatGPT client ID. |
| `MAIL_PROVIDER`, `BREVO_API_KEY`, `MAIL_FROM` | `brevo`, private restricted API key, provider-approved sender. |
| `MAIL_SENDER_NAME`, `BREVO_DAILY_LIMIT`, `PASSWORD_LINK_MINUTES` | Defaults `AetherQore Workspace`, `250`, `30`. |
| `PORT` | Render supplies it; no manual override needed. Local fallback is `10000`. |

`OWNER_PASSWORD` is retired and ignored. **Do not set `BOOTSTRAP_OWNER_EMAIL` or `BOOTSTRAP_OWNER_PASSWORD` in Render runtime settings.** They are temporary inputs to an explicit local bootstrap command only; the password is hashed before storage. Runtime starts without them. Auth0 web-login variables are retired. Per-user MCP issuer/subject links are database records, not `MCP_OAUTH_SUBJECT`/`MCP_OAUTH_OWNER_ID` runtime settings and never inferred from email.

Use a pooled Neon URL for normal runtime if appropriate, and a **direct** URL (without `-pooler`) for migrations/import/backup. Put the same runtime configuration in the private migration env file but change its `DATABASE_URL` to the direct endpoint. Never print either URL. The container uses current psycopg/libpq and CA certificates.

## Build and local checks (no hosting deployment)

From the repository root, with Docker Desktop running:

```sh
docker build --platform linux/amd64 -t aq-workspace:render-free .
.venv/bin/python scripts/verify_container.py --image aq-workspace:render-free
```

The smoke check uses only its own disposable local PostgreSQL 17 and app containers. It checks migrations, a fresh owner, runtime without bootstrap credentials, frontend/API/metadata, agent approval boundaries, persistence and safe logs, then removes its own test resources. Never substitute a Neon or real AQ URL into test fixtures.

## Choose one database path before first hosting deployment

The following commands are instructions for later, **not executed against Neon during preparation**. Use the exact tested image `aq-workspace:render-free`. Do not perform migrations during Docker build. Before each upgrade, back up the target, stop application writers and ensure only one migration/import process runs. Alembic runs upgrade migrations in PostgreSQL transactions; no automatic downgrade, wipe, bootstrap fallback or schema recreation exists.

Migrate and check the chosen target from your trusted local machine, without Render shell/pre-deploy access:

```sh
docker run --rm --env-file /private/tmp/aq-migration.env \
  --entrypoint python aq-workspace:render-free -m alembic upgrade head

docker run --rm --env-file /private/tmp/aq-migration.env \
  --entrypoint python aq-workspace:render-free -m alembic check

docker run --rm --env-file /private/tmp/aq-migration.env \
  --entrypoint python aq-workspace:render-free -m alembic current
```

`current` must show `0009 (head)`. Stop if any command fails. Do not start the hosted service until the selected fresh/import procedure succeeds. Migrations do not create an owner or prove user access.

### A. Fresh, empty installation only

After migrations, fill `/private/tmp/aq-bootstrap.env` using `deploy/bootstrap.env.example`. Set `BOOTSTRAP_OWNER_EMAIL` equal to `OWNER_EMAIL` and choose a unique 8–128 character password privately. Do not reuse an example, shared password, MCP credential or signing key.

```sh
docker run --rm --env-file /private/tmp/aq-migration.env \
  --env-file /private/tmp/aq-bootstrap.env \
  --entrypoint python aq-workspace:render-free -m app.bootstrap
```

This command takes the shared workspace transaction lock and refuses **any existing persistent data**, including users/memberships/identities/records/audit entries; only the migration workspace seed is allowed. It creates one verified native owner, stores an Argon2 password hash, and prints only the resulting user UUID. Repeating it fails closed without changing credentials. Remove the temporary bootstrap file securely after success; do not upload it to Render. The owner account remains usable through its database hash after the environment password is removed. Use normal password recovery/rotation afterward, never bootstrap.

For local development outside Docker, `python -m app.bootstrap` can prompt for the password/confirmation in a local TTY; a noninteractive command requires the temporary variable. No password is printed or logged.

Link MCP separately only after the owner verifies the intended authenticated Auth0 issuer and subject. Use the existing owner-only `POST /api/members/identity-link` with the resulting AQ user UUID. A matching email alone is insufficient. Keep provider admission explicit and require `email_verified` plus S256.

### B. Import the existing AQ installation

**Never run bootstrap before or after importing accounts.** Preserve the existing owner UUID/password hash and every membership/role/project grant/explicit OAuth link. Use the same owner identifier in runtime settings. Do not merge independent installations or turn a capacity record into an account.

1. Freeze writes and create a private consistent backup from the current SQLite installation:

```sh
cd backend
../.venv/bin/python ../scripts/backup_sqlite.py
cd ..
```

2. Keep the original database/backup untouched. If the frozen snapshot is older than `0009`, upgrade a separate copy to head and check foreign keys before import. Do not downgrade or wipe data. Migrate the empty direct Neon target using the commands above; do not create users there.
3. In `/private/tmp/aq-import.env`, privately set `TARGET_DATABASE_URL` to the same direct Neon target and `SOURCE_SQLITE_PATH=/migration/source.db`, using `deploy/import.env.example`. Set `AQ_SQLITE_SNAPSHOT` below to the absolute path of the frozen, migrated copy; the path itself must contain no credentials.

```sh
export AQ_SQLITE_SNAPSHOT='/PRIVATE/PATH/FROZEN_SNAPSHOT_AT_0009.db'
docker run --rm --env-file /private/tmp/aq-migration.env \
  --env-file /private/tmp/aq-import.env \
  --mount "type=bind,source=$AQ_SQLITE_SNAPSHOT,target=/migration/source.db,readonly" \
  --entrypoint python aq-workspace:render-free /app/scripts/migrate_sqlite.py
unset AQ_SQLITE_SNAPSHOT

docker run --rm --env-file /private/tmp/aq-migration.env \
  --entrypoint python aq-workspace:render-free -m alembic check
```

The import requires source and target at `0009`, refuses nonempty persistent target tables, and performs one PostgreSQL transaction with canonical row-hash verification before commit. It preserves workspace, users/password hashes/verification flags, memberships, project grants, explicit issuer+subject OAuth links, capacity links, comments/replies, proposals, audit history, invitations, mentions, invitation idempotency receipts, delivery metadata and conservative daily budgets. It does not copy human sessions, throttles, reset/verification capabilities or operational connection evidence: users sign in again and request fresh verification/reset links. Reissue pending email links using the hosted application origin. UUIDs and record versions are preserved. Copy errors are sanitized and roll back; there is no overwrite flag.

Verify copied counts, memberships, both explicit owner identities where present, project versions, pending proposals, cost currencies and representative audit entries before reopening writes. Do not treat the local ChatGPT verification timestamp as hosted verification. If the source is PostgreSQL rather than SQLite, use a separately rehearsed logical backup/restore plan; do not use the SQLite copier.

## Hosted MCP and Auth0/ChatGPT review

The hosted public resource and token audience are both **`https://YOUR_HOST.onrender.com/mcp`** (no trailing slash). nginx forwards privately; do not advertise loopback as the hosted audience. Keep the local tunnel API, registration, runtime key and verified identity mappings intact during cutover.

Before applying external configuration, review these changes:

1. Register/select a dedicated hosted Auth0 API with the exact HTTPS identifier, RS256 and only `aq:agent`. Do not change the existing tunnel API identifier.
2. Register/select the intended hosted ChatGPT OAuth client. Use authorization-code flow, **S256 PKCE**, and the token-endpoint method matching ChatGPT (the verified local setup uses `client_secret_post`). Authorize only `aq:agent` under **User-Delegated Access** for this client/API pair; reusing the local client does not copy the local API grant to the hosted API. Verify the production API shows 1/1 user-delegated permissions for the intended client before Connect; leave Client/M2M and Anonymous access unauthorized. Do not select all/future scopes.
3. Review the actually deployed login Action and its exact client IDs/verified-user admission. Preserve explicit provider admission and PKCE. `deploy/auth0-team-login-policy.js` is a staged legacy artifact referencing an obsolete AQ Web client; do not deploy it unchanged or create an AQ web OAuth login. Native AQ sign-in remains email/password. Provider changes need separate review.
4. In the intended ChatGPT workspace create/select the hosted connection using its public resource. Capture the **exact callback from that actual registration** and allow only that callback in Auth0. Do not assume the local development callback applies. Enter the client secret only in ChatGPT's secure OAuth form, never AQ runtime, frontend, logs or Git.
5. Use preserved explicit issuer+subject links after import. A different issuer/subject requires explicit owner-reviewed linking, never email matching. Existing membership/grants/agent-enable flags remain authoritative. Only humans with owner role approve/reject proposals in AQ.
6. Run the real hosted read → pending version-bound proposal → owner approval → exact saved value/version read-back, then restart and read again to prove Neon persistence. Discovery, health, synthetic tokens and the successful local tunnel test are not hosted acceptance.

The local Google-identity workflow was verified on 26 November 2026; see [its receipt](oauth-connection-diagnosis.md). It is not proof of this new resource/client deployment.

The existing hosted `https://aq-hq.onrender.com/mcp` registration subsequently passed its own read → proposal → human owner approval → versioned read-back on **30 November 2026**. AQ recorded end-to-end verification at **22:55 UTC** (UI minute precision). See [the separate hosted receipt and grant diagnosis](oauth-connection-diagnosis.md#final-hosted-verification-receipt--30-november-2026). This is historical evidence for that deployment/identity binding, not proof for other environments or identities.

## Render settings and rollback

When separately authorized: select Docker, **Free**, existing repository/Dockerfile, image CMD (no command override), `/readyz`, and privately supplied runtime variables. Do not add a paid database, persistent disk, shell, pre-deploy command, or bootstrap secrets. No domain purchase is required for `onrender.com` hosting; email sender requirements are separate. Keep auto-deploy off until the owner chooses otherwise.

Before upgrades retain an encrypted logical backup and the last working image digest. Check Neon plan-specific restore/retention limits in the account; do not assume paid Render PITR exists. Schema rollback is not automatic: an older image must remain schema-compatible, or restore a tested backup to a separate target after owner review. Never drop production tables to get a deployment green. Restore drills must use disposable targets.

## Official references

- [Render Free restrictions and sleep](https://render.com/docs/free)
- [Docker and image CMD](https://render.com/docs/docker)
- [Render port binding](https://render.com/docs/web-services#port-binding)
- [Pre-deploy availability](https://render.com/docs/deploys#pre-deploy-command)
- [Neon direct versus pooled connections](https://neon.com/docs/connect/connection-pooling)
- [Neon TLS and channel binding](https://neon.com/docs/connect/connect-securely)
- [OpenAI MCP authentication](https://developers.openai.com/plugins/build/auth)

### Optional GitHub App

The local GitHub integration release introduced additive migration **0009**; the current release requires **0010** before readiness passes. See [GitHub App deployment settings and setup](github.md) for exact implemented callback/webhook paths, minimum permissions, private Render variables, identity confirmation, durable issue delivery and Render Free sleep limitations. Native AQ login and Auth0 MCP configuration stay unchanged. The data copier refuses nonempty GitHub integration tables until an explicit migration/reconciliation plan is reviewed.

### Display references and proposal withdrawal (revision 0010)

This release requires `python -m alembic upgrade head` followed by `python -m alembic check`, using the existing private migration configuration and migration/backup procedure above before starting the new image. Do not bootstrap existing accounts. Revision 0010 assigns permanent database-generated display numbers to existing records/proposals and permits the terminal `withdrawn` proposal state. UUIDs, record contents, versions, timestamps, accounts, identity links and audit history remain intact. Numbers share a workspace-wide allocator, may have gaps, and are not secrets or authorization credentials. API/tool arguments still use full IDs. The SQLite→PostgreSQL copier preserves numbers and advances the PostgreSQL allocator after import. Downgrade removes display references and is refused if withdrawn proposals exist; back up before any reviewed downgrade.

Frontend details show labels such as Task #123 and Proposal #124. Known identifiers in proposal explanations are substituted only for display; full stored text remains unchanged. Forty-character commit hashes are shown with seven characters. Historical explanation IDs unavailable to the current user remain unchanged rather than inventing a reference or exposing another user's records. MCP instructions request these labels in human-facing text and retain UUIDs in tool calls. Refresh the existing ChatGPT app tools after publishing; no duplicate registration or new permissions are needed.

# Production deployment and operations

## Decision prepared for review — not deployed

Use one paid, always-running Render Docker web service plus managed PostgreSQL in Frankfurt. nginx serves the existing Vite build and proxies `/api` to private REST and `/mcp` to private OAuth-only MCP. Both Python listeners bind only `127.0.0.1`. No embedded model or OpenAI model API calls are introduced. All data lives in managed PostgreSQL; no application disk is required.

Direct HTTPS Streamable HTTP is the proposed production connection. It removes a local Mac, tunnel runtime key and polling client from the availability chain. Auth0 admits explicitly authorized verified identities; AQ resolves issuer + subject to active workspace memberships and applies each user’s current project permissions with proposal-only agent writes. Keep the existing local OAuth tunnel and registration until the hosted replacement passes acceptance. A hosted tunnel is appropriate if inbound public HTTPS is prohibited, but adds an always-running tunnel client/runtime credential and private-network operations. Neither option bypasses Auth0 or owner approvals. [OpenAI authentication](https://developers.openai.com/plugins/build/auth) · [Tunnel routing](https://github.com/openai/tunnel-client/blob/master/docs/connectors.md).

Budget estimate: $7/month web compute plus approximately $6/month minimum PostgreSQL compute, with storage, bandwidth, tax, domain and any Auth0 plan charges additional. Render currently lists expandable database storage at $0.30/GB; confirm the live checkout total and instance availability before purchase. The Blueprint uses the still-supported legacy plan IDs `starter` and `basic-256mb`. The small web instance is a starting point, not a load-tested capacity promise; concurrent Argon2 verification is bounded and each Python listener caps concurrency at 32, but Argon2 login and two Python services may require an upgrade after observing memory. Do not use sleeping/free services for MCP. [Render pricing](https://render.com/pricing) · [plan IDs](https://render.com/docs/compute-plans).

## Files and commands

- `Dockerfile`: Node 22 frontend build; Python 3.13 backend with exact runtime dependency versions; test/lint tools excluded; non-root runtime.
- `render.yaml`: paid web/database Blueprint; explicit migration pre-deploy; automatic deploy disabled.
- `deploy/start.py`: validates production OAuth/config, starts private REST and MCP plus nginx, terminates all if a child exits, and drains on SIGTERM. No startup DDL/bootstrap.
- `deploy/nginx.conf`: HTTPS-facing routing, SPA fallback, body/time/rate limits, security headers, non-buffered MCP and payload-free JSON access logs.
- `deploy/production.env.example`: environment checklist, placeholders only.

Local container verification once Docker Desktop is running (does not push or deploy):

```sh
docker build --platform linux/amd64 -t aq-workspace:local-review .
.venv/bin/python scripts/verify_container.py --image aq-workspace:local-review
# Supply a private production environment file locally, excluded from source control.
docker run --rm --env-file /PRIVATE/PATH/production.env -p 127.0.0.1:10000:10000 aq-workspace:review
```

The production image needs a migrated PostgreSQL database with the mapped owner already copied/bootstrapped. Never point rehearsal tests at a real database. Host TLS is terminated by Render; do not expose the container directly to the internet. Build from a clean source checkout; never include `.env`, database, private key or dependencies in the Docker context. Base images track supported patch releases; retain the deployed image digest for rollback and rebuild after security updates.

## Deployment account actions, in order

These are instructions for the owner to perform later. Preparing these files does not authorize pushing, applying the Blueprint, provisioning services, deploying or making purchases.

1. Approve the hosting target, region and actual quoted recurring cost. No hosting resource has been purchased or provisioned.
2. Put this source in a private Git repository you control (the current folder has no `.git`). Inspect the staging list for secrets/database/backups before pushing. Authorize Render access to only that repository. Do not upload the current private `.env`.
3. Create the managed database first in the chosen region. Keep external database access disabled by default. For the one-time import, use a narrowly scoped temporary IP allowlist and remove it immediately afterward, or use a private-network administrative job.
4. Freeze writes during cutover, back up the current SQLite database, and rehearse the copy against a separate database. Run target migrations and the verified copy procedure below. Keep the source unchanged and available for rollback. Do not run bootstrap before copying existing users; it would make the target nonempty. The owner UUID/password hash are preserved.
5. Set up a separate production Auth0 API whose identifier is **exactly** `https://HOST/mcp` (no trailing slash). Reuse the verified tenant/user, register a dedicated production ChatGPT Regular Web Application, grant `aq:agent`, use RS256, authorization-code with S256 and `client_secret_post`. Do not change the existing tunnel API's identifier. Prepare the shared Action in `deploy/auth0-team-login-policy.js`, native AQ email verification/recovery and per-user MCP admission/membership as described in [the shared Auth0 runbook](auth0-mcp.md). Do not apply provider changes silently or delete the existing development registration/tunnel.
6. If refresh access is desired, enable the Refresh Token grant and API offline access, request `offline_access`, configure expiration/rotation according to Auth0 policy, and verify a real refresh. AQ never receives/stores the ChatGPT client secret or refresh token. AQ human sign-in uses local passwords and verified email links; no AQ Web Auth0 client is required. The shared Action checks explicit admission and verified identity before its refresh-flow exception; a refresh token must not admit a different identity. If refresh isn't configured, reauthorize when the short-lived Auth0 token expires. The staged Action fields match [Auth0's current event reference](https://auth0.com/docs/actions/reference/post-login/post-login-event-object): `event.request.query`, `event.transaction.protocol`, `event.user.email_verified`. Its behavior is locally tested; this does not prove hosted deployment or refresh success.
7. Configure the Blueprint secrets in Render's secure environment UI. Use two different CSPRNG-generated URL-safe values of at least 48 characters (recommended `secrets.token_urlsafe(48)` generated into your password manager locally) for JWT and agent keys. Do not reuse local secrets. Set the real owner email and a strong bootstrap password (bootstrap is manual and never resets an existing user's hash). `MCP_OAUTH_OWNER_ID` is the copied AQ user UUID. Set the actual public host in `ALLOWED_HOSTS` along with `127.0.0.1,localhost`; use only the HTTPS origin in `CORS_ORIGINS`. `API_URL` remains private loopback. Leave `MCP_OAUTH_TUNNEL_ID` empty for direct HTTPS.
8. Review/apply the Blueprint only after costs and access are approved. `preDeployCommand` runs `python -m alembic upgrade head`; start command is the image CMD. The first incomplete web deployment may fail closed until import and owner mapping are finished. Never weaken validation to get it green.
9. In ChatGPT create the intended hosted OAuth registration using the public URL, capture its **actual callback**, and add only that exact callback to the production Auth0 application's Allowed Callback URLs. The existing development callback was `https://chatgpt.com/connector_platform_oauth_redirect`; confirm what the new setup shows. Enter the production client secret directly in ChatGPT's secure form. Do not paste it into chat or AQ.
10. Verify health, hosted persistence across a restart/redeploy, owner login/logout, mobile/desktop UI, metadata, unauthorized rejection, tools and the full acceptance flow below before switching daily use or retiring the local connection.

## Database migration and cutover

Run commands from `backend` unless noted. Stop writes during backup/import/cutover; record the cutover time. Backups contain private records and password hashes: store encrypted, access-restricted, and never in Git or chat.

```sh
../.venv/bin/python ../scripts/backup_sqlite.py
```

This creates a new mode-600 file under ignored `.venv/aq-backups`, uses SQLite's consistent backup API and checks integrity. Record the resulting path privately. For a local schema upgrade, run `python -m alembic upgrade head` only after backup. Migration `0002` preserves domain/audit rows and adds constraints, revocable sessions and throttle buckets. Existing pre-migration bearer sessions intentionally require sign-in again.

To import into a **new empty** PostgreSQL target, enter its URL securely in a local shell without command-line arguments or history literals (bash example):

```bash
read -rsp 'Target database URL (hidden): ' TARGET_DATABASE_URL
printf '\n'
export TARGET_DATABASE_URL
# Source must be the frozen backup, never a changing live SQLite file.
export SOURCE_SQLITE_PATH='/PRIVATE/PATH/FROZEN_BACKUP.db'
DATABASE_URL="$TARGET_DATABASE_URL" ../.venv/bin/python -m alembic upgrade head
../.venv/bin/python ../scripts/migrate_sqlite.py
DATABASE_URL="$TARGET_DATABASE_URL" ../.venv/bin/python -m alembic check
unset TARGET_DATABASE_URL SOURCE_SQLITE_PATH
```

The copy requires source and target schema revision `0006`, refuses nonempty persistent-data tables, and copies workspace, users, memberships, project grants, OAuth identity mappings, capacity links, comments, proposals, audit, invitations and mention notifications in one PostgreSQL transaction. It compares canonical row hashes before committing, preserving IDs, timestamps, data and versions. Sessions, throttle counters and integration evidence are intentionally not migrated. Any failure rolls back the copy. There is no overwrite/reset flag. Do not bootstrap an owner into the target before importing. For a genuinely empty installation only, run `python -m app.bootstrap` after migrations with the configured owner credentials; obtain the new UUID for the mapping.

Verify row counts, all project versions, pending proposals, costing currencies and audit examples in the hosted application before reopening writes. Keep the source and backup; do not silently merge writes made on both installations.

## Backup, restore and rollback

Paid Render Postgres currently provides point-in-time recovery: 3 days on Hobby, 7 days on Pro or higher. Recovery creates a separate database; validate it before changing service connection settings. Provider logical backups have separate retention. [Official recovery procedure](https://render.com/docs/postgresql-backups).

Also schedule encrypted off-provider backups daily, retain daily/weekly copies according to business policy, and rehearse restores monthly. Use matching PostgreSQL client tools. Supply `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` and `PGSSLMODE=verify-full` plus the provider CA through the local secret manager/environment; never put a credential-bearing URL in command arguments:

```sh
umask 077
pg_dump --format=custom --file /PRIVATE/PATH/aq-backup.dump
pg_restore --list /PRIVATE/PATH/aq-backup.dump
# Restore only to a separately created, EMPTY recovery database selected in PG* env.
pg_restore --exit-on-error --single-transaction --no-owner --no-privileges /PRIVATE/PATH/aq-backup.dump
```

A backup listing is not a restore test. In recovery: keep normal writes stopped, restore to a new database, run readiness/migrations and row comparisons, log in, verify an owner-approved disposable proposal, then switch the private connection string and redeploy. Never restore over the only current database.

For application rollback, redeploy the last reviewed immutable image. This migration is additive; retain the current schema when rolling back to compatible code. Avoid schema downgrades in production. To roll back the initial SQLite-to-PG cutover before new hosted writes, repoint users to the retained local installation. After hosted writes occur, freeze both sides and reconcile/export them before any source switch; the old SQLite snapshot cannot contain those new records. Record the accepted data-loss window and recovery time with the owner. Backups do not imply high availability: the starter database is a single-instance deployment.

## Security and monitoring

- Owner sessions use signed, expiring JWTs plus a server-side session row; logout deletes the row. Only the configured owner's email/account is accepted. Argon2 remains the password hash. No auth cookie is used; browsers explicitly send an Authorization header from sessionStorage, so cookie-based CSRF does not apply. XSS remains a bearer-token risk: HTTPS, CSP, no inline scripts, no unsafe HTML injection and short sessions reduce it. For password rotation, run `python -m app.owner_password` from `backend` in an interactive local/host terminal. It verifies the current password, prompts securely twice, revokes every owner session, and audits the event without passwords/hashes. Use it before cutover if the existing password is weak; changing the bootstrap environment alone does not change the stored hash. No MFA/account-recovery UI is implemented.
- Auth0 access tokens are checked for RS256 signature/JWKS, issuer, audience, expiry, scope, subject and expected client. Each mapped Auth0 user gets only their current project/role permissions, with proposal-only writes. Human AQ sessions are a separate credential. Removing the AQ mapping rejects future MCP calls even with a still-valid Auth0 token. Auth0 revocation is not an immediate resource-server JWT revocation list: use short token TTLs and disable the mapping during an incident.
- Login IP/account counters are persisted and atomic across workers. Public nginx also rate-limits API/MCP traffic and caps bodies at 1 MiB; do not expose private listeners. Proxy headers are trusted by Uvicorn only from loopback nginx. nginx overwrites client-supplied forwarding headers. On Render the edge limiter can aggregate requests behind the load balancer IP; do not weaken trust to arbitrary X-Forwarded-For just to obtain per-user IPs. Monitor 429s before tuning.
- JSON request logs contain generated request IDs, route templates, method, status and duration only. No bodies, query strings, tokens, cookies or Authorization headers are logged. Error responses omit exception details. Do not enable raw tunnel logging or framework debug. Audit history remains private application data, separate from access logs. Configure platform retention/access controls, alert on 5xx, 401/403 spikes, 429s, readiness failure, memory and pool/lock timeouts. Review database growth/backups regularly.
- `/api/health` and `/healthz` are liveness only. `/api/ready` and `/readyz` check DB connectivity and exact schema revision without disclosing DSNs, accounts or counts. The supervisor terminates the container if REST, MCP or nginx exits. Monitor authenticated smoke checks separately; health alone does not test user authorization or ChatGPT.
- PostgreSQL writes take a workspace-wide advisory transaction lock, preventing cross-record dependency write skew. Version checks remain mandatory. Approval records, domain writes and audit entries commit atomically; identical request/decision retries return existing results. JSON references remain service-enforced; unsupported direct SQL bypasses these guards. Single-workspace serialization trades throughput for integrity; revisit before multi-workspace scale.
- Use Python 3.13 and Node 22.12+ LTS (24 is also supported). Install backend development/check environment from `requirements.lock.txt`; the image uses `requirements.runtime.lock.txt` with matching shared versions and no test/lint tools. Install frontend with `npm ci`; review lockfile updates and run all checks. The local container checker exercises the built image with disposable PostgreSQL 17, nginx, migrations, synthetic owner/agent boundaries, proposal approval/retry, logout and restart persistence. Hosted DNS, TLS, backups and real Auth0/ChatGPT acceptance still need deployment validation.

## Diagnose the unresolved ChatGPT connection

**UNVERIFIED**: the current development registration uses OAuth but Connect stalled before Auth0 opened. Earlier evidence showed healthy polling, no new dispatched MCP request during the stall, a matching `client_secret_post` setting and a saved exact callback. That narrows the observation; it does not prove a ChatGPT defect or prove the application's metadata is correct. Preserve provider logs/request IDs and timestamps for support; never export raw HARs, authorization codes, access tokens or client secrets into chat.

Run `python scripts/check_mcp.py https://HOST/mcp` from the repository root. It reports status-only challenge/resource/issuer/S256 checks. Optional `--authenticated` securely prompts locally for an Auth0 access token and checks initialization/tool discovery. These are local diagnostics, not ChatGPT verification.

| Stage | Evidence and safe next check |
| --- | --- |
| Resource discovery | 401 with WWW-Authenticate and metadata URL; metadata `resource` must equal public `/mcp`, issuer exact, scope `aq:agent`. |
| Authorization launch | ChatGPT should open the expected Auth0 tenant with correct client ID, resource/audience, exact redirect and S256. If no Auth0 page/event exists, inspect ChatGPT's visible error and browser popup behavior; avoid speculative auth downgrades. |
| Callback | Compare the actual ChatGPT callback with Auth0 Allowed Callback URLs; investigate Auth0 tenant logs for mismatch/access-denied. AQ does not handle this callback. |
| Token exchange | Check Auth0 success/failure event status and client authentication method. The code/secret/PKCE verifier belong to ChatGPT and Auth0, not AQ logs. |
| MCP initialize/tools | Correlate AQ's generated request IDs, 401/403/200 status and tunnel dispatch counters where applicable; map only the intended subject/client. |
| Acceptance | Confirm live data and owner approval, not only an installed plugin or list of tools. |

Do not automatically create another registration or delete the current one to retry. Production uses a different resource/client only after review, without altering the existing tunnel setup.

## Acceptance and evidence record

1. Read **AQ MCP verification project** in ChatGPT and compare ID/version with AQ.
2. Submit one small update proposal with the current version and a unique idempotency key. Confirm it stays pending and the project stays unchanged.
3. Pause: the owner personally reviews and approves inside AQ. The agent must never approve/reject its own proposal.
4. Read via ChatGPT again; compare saved value, incremented version, proposal result and audit entries.
5. Restart/redeploy the hosted service and read again to prove managed persistence.

Record each checkpoint as local, deployed, or end-to-end verified with date and non-secret IDs. Do not mark connected before all required live steps pass.

## Workspace Settings evidence

`GET /api/workspace/settings` is available to active human members and returns only their own account, role, permissions, personal connection evidence and the public shared MCP setup endpoint. It never returns client secrets, signing keys, backend credentials or another member's evidence. Owner-only member/invitation management is separate. Settings includes real endpoint-copy, open-ChatGPT-setup and personal access enable/disable controls; there is no fabricated connect API.

- **Configured:** shared OAuth configuration and this member's explicit identity mapping are ready. This is not proof of provider authorization or current connectivity.
- **Activity observed:** an OAuth-authenticated MCP request for this mapped member reached AQ. Discovery, health, stdio and static-token requests do not count.
- **Verified:** that authorized integration read a permitted project/task version, submitted one matching update proposal afterward, an owner approved in AQ, and MCP read back exactly the saved data and incremented version. This is historical workflow evidence, not continuous availability or proof of the actual ChatGPT browser workflow.
- **Disabled:** personal agent access or the mapped identity is disabled. Historical timestamps remain distinguishable from current authorization. Existing bearer tokens fail on their next request; human access is independent. AQ cannot delete a saved ChatGPT connection or revoke a token held by Auth0/ChatGPT.

Revision `0005` creates the shared workspace/account model and backfills the original owner and previously explicit OAuth mapping. It preserves existing records/comments/proposals/audit IDs and values. Revision `0003` integration evidence is retained historically but not assigned to arbitrary new members; personal evidence uses user/identity/configuration-bound hashes. Migration/import does not invent verified status. Fresh imports intentionally do not copy sessions, transient OAuth login state, throttle counters or operational evidence.

Back up and stop writers before `python -m alembic upgrade head`; check with `python -m alembic check` before restarting. Readiness requires revision `0006`; startup performs no DDL. Downgrading removes membership/identity/notification data, so preserve a backup and do not roll back after onboarding teammates without an explicit data recovery plan.

Native sign-in variables: `PUBLIC_APP_URL`, `MAIL_PROVIDER`, `MAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `PASSWORD_LINK_MINUTES`. Production app URLs must use HTTPS and verification/recovery require configured TLS SMTP. AQ Web Auth0 variables are retired; preserve ChatGPT's exact MCP OAuth callback. The original owner-subject environment fields are migration inputs only. See [shared Auth0/invitation/ChatGPT instructions and acceptance checklist](auth0-mcp.md) and [permission matrix](team-permissions.md). No external changes have been applied.


The import accepts only the configuration-only `workspace` row seeded by the empty migration. It verifies every other persistent-data table is empty before replacing that seed inside the copy transaction. It preserves the source workspace name and hashes every copied row, including memberships/identities, one-level comment replies and notifications. It refuses a second import without overwriting existing data.


## Native login upgrade (revision 0006)

Back up and stop writers, run Alembic upgrade/check, then restart. All prior user hashes, roles, grants, identity links, records and audit entries remain intact. Existing OAuth-only users establish local passwords through verified email recovery, not shared/default passwords. The old human OAuth routes cannot issue AQ sessions; MCP OAuth remains independent. No Auth0 tenant changes are needed to disable web login.

Configure a trusted HTTPS `PUBLIC_APP_URL` and TLS SMTP through private server/host settings. Without email configuration, the owner can still sign in with the preserved password, but enrollment verification and recovery cannot send mail. Owner-only email diagnostics distinguish configuration and SMTP acceptance from actual inbox verification. No test mailbox or credential was supplied during implementation; actual delivery is unverified. See [native authentication](native-auth.md) for limits, failure handling, mailbox acceptance and recovery operations. Copy tools intentionally discard temporary verification/reset tokens and diagnostics during cutover; request new links afterward.

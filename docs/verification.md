# Production preparation verification — 24 November 2026

Status: locally prepared and tested. No Git push, hosted deployment, hosting provision, or purchase was performed. The live ChatGPT connection remains **UNVERIFIED**.

## Baseline before hardening

- Existing frontend: 4 interaction tests passed; production build passed.
- Backend: 15 passed, 3 failed. The failures came from HTTP tests loading the live OAuth `.env`; isolated test configuration fixed this without weakening authorization assertions.
- Alembic schema check passed before changes.
- This folder has no Git repository, so unrelated work could not be classified with Git. A pre-change source snapshot was retained privately; existing UI/CSS and local OAuth/tunnel settings were preserved.

## Passing local checks

| Check | Observed result |
| --- | --- |
| Backend SQLite suite | 25 passed; 2 PostgreSQL-only concurrency tests skipped |
| Backend PostgreSQL 15, Python 3.13 | All 27 passed, including cross-record cycle prevention, simultaneous proposal retries and exactly-once approval |
| Frontend React/jsdom | 7 passed: original project/scope/cost/approval checks plus logout, expired-session and non-JSON proxy failures |
| TypeScript + Vite | Production build passed; green CSS/design unchanged |
| Clean dependency installation | Pinned Python 3.13 dependencies installed; frontend `npm ci` and image build installation succeeded |
| Advisory audits | pip-audit of backend lock: no known advisories; npm audit after compatible Vitest update: zero advisories across production/development dependencies |
| Dependency consistency | `pip check` passed; runtime lock is a version-identical subset excluding test/lint packages |
| Alembic | SQLite `0001` → `0002` and fresh PostgreSQL upgrades passed; no new upgrade operations detected |
| Data-preserving rehearsal | Canonical hashes preserved across SQLite upgrade, all four domain tables copied to empty PostgreSQL with matching hashes, repeated copy refused |
| Existing local database | Private SQLite backup passed integrity check; post-upgrade hashes matched users, records, proposals, versions and audit history |
| Local owner session | Login, authenticated read, server logout and rejection of the old token passed |
| Local stdio MCP | Seven tools discovered, live read passed, one labeled pending smoke proposal created; not applied |
| Auth0 staged Action | Seven local behavior tests passed, including verified subject, S256, malformed/missing PKCE, refresh restrictions and unrelated-client isolation |
| Render Blueprint | Validated against Render's official JSON schema; no remote Blueprint application |
| Docker | Native arm64 and production-target Linux amd64 images built locally; non-root nginx syntax check passed |
| Full amd64 image + PostgreSQL 17 | Production startup, migrations, readiness, SPA fallback, headers, unauthorized 401, metadata, owner login, agent write/approval denial, synthetic proposal retry/approval, versioned read-back, database persistence across restart, logout replay rejection and generated-credential log scan all passed |
| Static Python checks | Compilation and undefined/unused-name checks passed for application/operational scripts |

The container restart checker originally failed because Docker reassigned its random loopback port. Re-reading the port after restart fixed the harness; persistence and authorization assertions were retained and then passed. Synthetic test containers/networks are removed automatically. The completed local image can be rebuilt using the instructions below.

The test suite emits a dependency deprecation warning about Starlette's httpx test adapter. It does not affect the observed test results; migrate the test adapter when the SDK/framework stack supports it consistently. No tests were weakened to suppress failures.

## Reproduce locally

```sh
# From backend, using the pinned Python environment:
../.venv/bin/python -m pytest -q
../.venv/bin/python -m alembic check
# From frontend, Node 22.12+ or 24 LTS:
npm ci
npm test
npm run build
# From repository root:
node --test deploy/auth0-login-policy.test.cjs
docker build --platform linux/amd64 -t aq-workspace:local-review .
.venv/bin/python scripts/verify_container.py --image aq-workspace:local-review
```

The container checker uses only generated synthetic credentials, isolated local containers and a loopback port. It does not push images or use real AQ data. PostgreSQL backend tests can additionally run with `AQ_TEST_DATABASE_URL` pointing to a deliberately disposable database; fixtures recreate its tables. Never point tests at actual AQ storage. `.github/workflows/verify.yml` prepares these checks for the owner's eventual repository; it has not run on GitHub.

## Remaining verification boundaries

- No public deployment, DNS/TLS endpoint, managed database, provider backup schedule or disaster recovery target has been provisioned or tested. The owner will perform GitHub/deployment steps independently.
- Auth0's existing verified user, deployed Action and callback configuration were preserved. The staged production Action was tested locally, not deployed into Auth0. Actual refresh-token exchange is unverified.
- The development ChatGPT registration advertises OAuth, but authorization previously stalled before Auth0 opened. Healthy tunnel polling and local tests do not establish the cause or prove a ChatGPT connection. See `production.md` for stage-by-stage diagnostics.
- The required actual ChatGPT acceptance remains outstanding: read **AQ MCP verification project**, submit a version-bound proposal, pause for the owner to approve in AQ, then read the saved change/new version back. Do not approve on the agent's behalf or mark the connection verified early.
- A labeled disposable local MCP smoke proposal remains pending in AQ; the owner may reject it. No real project was changed by that check.
- Automated frontend tests cover representative forms and approval review. No new full desktop/mobile browser walkthrough was completed during this production-hardening pass; the layout/CSS were preserved.
- Container checks are functional smoke checks, not load/penetration testing or a high-availability guarantee. Monitor memory, latency, pool usage, 429/5xx rates and backup restores after the owner's deployment.

See [production deployment and operations](production.md) for environment values, migrations, backups, rollback, Auth0 setup and precise acceptance requirements.

## Comments implementation — local checks, 24 November 2026

Results: SQLite **33 passed, 2 PostgreSQL-only skips**; PostgreSQL **35 passed**; frontend **17 passed**; frontend production build passed; SQLite and PostgreSQL Alembic checks passed. The existing Starlette/httpx deprecation warning remains. Read-only checks against the restarted local services passed, including authenticated comment listing and unauthenticated OAuth MCP rejection.

Added additive migration `0004` and shared services for owner comments and owner-approved agent comment proposals. Backend tests cover authenticated authorship, outsider rejection, agent direct-write/approval rejection, own-comment permissions, content limits, one-level/cross-target replies, root/reply pagination, soft deletion, audit history, stale execution, idempotent approval and atomic rollback. MCP protocol tests exercise the three new read tools and a proposed reply through owner approval/read-back. Frontend tests cover safe literal HTML rendering, states, submission, conflict draft preservation, root pagination, deletion and approval comparison.

SQLite backup integrity was verified before the local upgrade; SQLite and synthetic PostgreSQL upgrades/schema checks passed. Final local MCP stdio smoke discovered ten tools and created one additional labeled pending test proposal without approval. No actual ChatGPT connection is claimed.

Browser verification could not be completed: the browser host was unavailable, Chrome returned no accessible window, and the Safari control documentation request timed out during automatic review. Desktop/mobile visual inspection remains for owner review. Nothing was pushed, deployed or provisioned.


## Shared team workspace — local checks, 24 November 2026

- SQLite backend: **45 passed, 3 PostgreSQL-only skips**. PostgreSQL backend: **48 passed**. These include two members with disjoint project grants, a viewer, verified invitation acceptance/expiry/reuse/cancellation/wrong identity, direct-ID and relationship isolation, user/agent impersonation denial, pending proposal boundaries, approval-time permission changes, versions/idempotency/atomic rollback, comment ownership/mentions/notifications, per-user evidence, access disabling and next-request suspension.
- Server-side OIDC tests: S256 PKCE, state cookie/hash, nonce, verified identity, signature/issuer/audience/expiry, no public signup, replay rejection and HTTP-only session handoff without URL tokens. Shared Action and preserved legacy Action: **14 Node tests passed**. No live Action was deployed.
- Frontend: **24 tests passed**, including owner invitation-copy workflow, personal disabled/historical connection status, viewer navigation/read-only comments, eligible user mentions, notification read state, existing forms, comparisons and safe text rendering. TypeScript/Vite production build passed.
- Migrations: populated SQLite `0004 → 0005 → 0004 → 0005` rehearsal and schema checks passed with root/reply comments and a pending proposal preserved. Synthetic PostgreSQL upgrade/schema check passed. The PostgreSQL copy rehearsal preserved membership/identity, root/reply comments, invitations and notifications, replaced only the empty migration seed, and refused a second import.
- Actual local upgrade: a fresh integrity-checked backup was taken before stopping/upgrading. All original columns/values in users, records, comments, proposals and audit matched the backup after migration; SQLite integrity and foreign-key checks passed. The original owner and exactly the previously explicit OAuth identity were backfilled. Original password, business records and decisions were not changed.
- Local amd64 production image `aq-workspace:team-review` built and passed disposable PostgreSQL 17/nginx startup, migrations, headers/SPA, unauthenticated rejection, discovery, synthetic owner/agent boundaries, approval/retry, restart persistence, logout replay and credential-log checks. No image was pushed.
- Browser host remains unavailable; no desktop/mobile visual walkthrough is claimed. Existing Starlette/httpx deprecation warning remains. No new dependencies were introduced.

External blockers: the separate AQ Web Auth0 client/secret/callback and staged shared Login Action/admission metadata must be configured by the owner. The existing tenant/tunnel/ChatGPT registration were preserved. Account/plan/workspace sharing entitlements were not changed or independently confirmed. Until external setup is complete, team invitation sign-in cannot complete against the live provider. See `auth0-mcp.md` for exact setup and owner/member acceptance steps.

Live verification remains outstanding: a real member's authorized read → proposed change → owner approval in AQ → versioned read-back through ChatGPT. Synthetic protocol tests and a healthy tunnel do not satisfy that. No real proposal was approved during this work. No GitHub push, hosting, purchase or deployment occurred.

Final running-service checks confirmed readiness, the preserved owner's password/session login, membership administration, personal settings and unauthenticated MCP rejection. The live AQ Web OAuth configuration reports **not configured**; no secret was requested through chat. The required stdio smoke discovered ten tools and added one clearly labeled pending test proposal, without approval or application. The owner can reject that proposal during review.


## Native email/password accounts — local checks, 25 November 2026

Implemented one native login page for owners, members and viewers. Removed the workspace-identity button and owner-only helper. Retired AQ web OAuth routes; Auth0/MCP issuer+subject links, client/audience/signature checks, per-user permissions and proposal-only agent writes remain intact.

- Backend SQLite: **52 passed, 3 PostgreSQL-only skips**. PostgreSQL: **55 passed**. Includes native invitation/email ownership, no public signup/automatic OAuth linking, OAuth-only password establishment on the same account, neutral recovery responses, request/token throttling, mismatched passwords, expired/reused links, cancellation, suspension/removal, concurrent single-winner redemption, outstanding-link invalidation, session revocation, role boundaries, safe failures, owner preservation and unchanged MCP authorization.
- SMTP adapter tests verify STARTTLS before authentication, certificate/hostname validation and configured sender handling. Mocked provider success/failure tests verify sanitized diagnostics and capability privacy. These are automated tests, **not actual email delivery**.
- Frontend: **29 tests passed**, including shared login, Forgot password/unavailable delivery, invitation verification, password confirmation, invalid/expired links, current role-aware screens and safe comments. TypeScript/Vite production build passed; the existing green login CSS/layout were retained.
- Migration `0006` upgrade/downgrade/re-upgrade rehearsals and SQLite/PostgreSQL schema checks passed. Existing columns in actual users, records, comments, proposals, audit, memberships, grants, invitations, capacity links and OAuth identities matched the fresh pre-upgrade backup. The original owner's native flag is enabled without replacing its hash. SQLite integrity/foreign-key checks passed. Existing OAuth-only hashes are disabled until verified recovery; no default/shared password was assigned.
- Local amd64 production image `aq-workspace:native-auth-review` built and passed the disposable PostgreSQL 17/nginx smoke checks, including migrations, original owner login, agent boundaries, synthetic approval/retry, persistence, logout replay and credential-safe logs.
- Running-service checks confirmed preserved owner login, protected email diagnostics, retired web OAuth (410), API readiness and unauthenticated MCP rejection. Required local stdio smoke discovered ten tools and created one labeled pending test proposal; it was not approved/applied.

**Real email delivery remains unverified.** Local `MAIL_PROVIDER` is `none`; SMTP is not configured and no authorized test mailbox was supplied. No verification/reset/test email was sent to any teammate or real mailbox. Configure an existing TLS SMTP provider and trusted app URL privately, then perform the delivered-email → actual link → new password → successful-login checklist in `native-auth.md` with an explicitly authorized test mailbox. Provider acceptance alone will not establish inbox success.

The browser access host was unavailable, so no visual browser walkthrough is claimed. The existing Starlette/httpx test-client deprecation warning remains. No Auth0 tenant change, proposal approval, GitHub push, hosting, purchase or deployment was performed. Live ChatGPT connection verification remains a separate outstanding real-member acceptance test.

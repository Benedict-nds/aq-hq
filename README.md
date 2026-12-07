# AetherQore Workspace

A working first increment of AQ's Product & Project Management application. ChatGPT is the intended manager, operating through MCP. The application itself needs no model API key.

## Included

- Owner login with Argon2 password hashing and expiring JWT sessions.
- Projects, product and technical scopes, milestones, tasks, team records, and cost sheets.
- SQLAlchemy persistence and Alembic migrations.
- Assignment, milestone/project validation, dependency cycle checks, prerequisite enforcement, and weekly capacity estimates across projects.
- Decimal cost calculation with contingency and markup. Taxes and actual-cost accounting are not included yet.
- Agent proposals with before/after review, owner approval, atomic application, optimistic concurrency, retry keys, and audit records.
- Stdio and authenticated Streamable HTTP MCP transports with ten tools for live reads and owner-reviewed proposals.
- React interface, SQLite local development, and optional PostgreSQL service.

No real AQ roster or existing project status has been invented or seeded.

## Run on your Mac

Use Python 3.13 and Node 22.12+ LTS (or Node 24 LTS). Extract this directory's contents into:

`/Users/benedicthavor-abrahams/Desktop/aq-workspace1`

From that folder:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock.txt
.venv/bin/python -m pip install --no-deps -e './backend[dev]'
python3 scripts/configure.py --email YOUR_EMAIL
npm --prefix frontend ci
```

Replace `YOUR_EMAIL` with your owner email. The configuration script generates private signing and agent keys. The explicit bootstrap command prompts for an initial owner password after migrations; it refuses any nonempty installation. It never overwrites existing configuration.

First terminal:

```bash
cd /Users/benedicthavor-abrahams/Desktop/aq-workspace1/backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m app.bootstrap
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Second terminal:

```bash
cd /Users/benedicthavor-abrahams/Desktop/aq-workspace1/frontend
npm run dev
```

Open `http://localhost:5173` and sign in with your configured email and password. Start by adding the team and a project.

`app.bootstrap` creates the initial owner only in an empty installation. Its temporary `BOOTSTRAP_OWNER_PASSWORD` is never a runtime credential or password-reset mechanism. Skip bootstrap when importing existing accounts. Teammates join through owner invitations, emailed verification links and a personal password. See [shared-account setup](docs/auth0-mcp.md) and [permissions](docs/team-permissions.md).

## Production preparation

See [Render Free + Neon deployment and operations](docs/production.md) for the Free Blueprint, local Docker migration/schema-check/bootstrap commands, existing-data import, and hosted HTTPS MCP setup. Prepared locally only; no deployment is authorized by these files. The verified local tunnel remains available; hosted OAuth must pass its own live acceptance test.

Migrations `0002` and `0003` add revocable owner sessions, shared login throttling, and backend integration evidence for Workspace Settings. Back up SQLite before upgrading; existing bearer sessions must sign in again. No domain data is reset.

## First project workflow

1. Create a project with a brief, priority, target date, and success criteria.
2. Add team members, skills, and weekly availability.
3. Add product and technical scopes with exclusions, assumptions, risks, and acceptance criteria.
4. Add milestones and tasks. Link tasks to owners and milestones; set estimates and dates.
5. Add cost lines, contingency, and markup. Review server-calculated totals.
6. Use the dashboard for progress, overdue work, blocked tasks, and capacity.
7. Review agent proposals, approve/reject them, and inspect Activity for before/after history.

## Local MCP over stdio

Stdio remains available to compatible local MCP clients. Start the backend first. Configure your client to execute:

```json
{
  "mcpServers": {
    "aetherqore": {
      "command": "/Users/benedicthavor-abrahams/Desktop/aq-workspace1/.venv/bin/python",
      "args": ["-m", "app.mcp.server"],
      "cwd": "/Users/benedicthavor-abrahams/Desktop/aq-workspace1/backend"
    }
  }
}
```

Configuration formats differ by client. A client without `cwd` support needs a local launcher that changes to `backend` before executing the command. The bridge loads `backend/.env` and uses the restricted agent key. Never place that key in frontend code.

| Tool | Purpose |
| --- | --- |
| `get_record_schemas` | Discover record fields and allowed values. |
| `list_records` | Read records, optionally filtered by project. |
| `get_record` | Read one current record and version. |
| `get_team_workload` | Read capacity for a week starting on Monday. |
| `propose_changes` | Submit creates/updates for owner review. |
| `list_proposals` | Check decisions and applied results. |
| `get_activity` | Read recent changes and audit details. |

Updates require full record data and `expected_version`. Omit computed `totals` from cost-sheet input. A retry key identifies one exact payload. Related new records must be created and approved first to obtain their IDs. Proposals are not applied until the owner approves them.

From the repository root:

```bash
.venv/bin/python scripts/smoke_mcp.py
```

This creates one pending test proposal. Reject it from Agent approvals afterward.

## Connect ChatGPT through Secure MCP Tunnel

**ChatGPT connection status: unverified.** Use OAuth for the private ChatGPT plugin. The separate static tunnel token remains available for local MCP testing.

1. Keep the existing tunnel and verify that it is associated with the intended Platform organization and ChatGPT workspace. The runtime key and plugin operator need Tunnels Read + Use. [OpenAI tunnel setup](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
2. Configure the shared Auth0 MCP API, application, and explicit per-user identity links as described in the [Auth0 setup guide](docs/auth0-mcp.md). AQ uses authorization code with S256 PKCE and resolves each verified issuer/subject to an active membership; the expected shared client and current project permissions are checked on every request.
3. Run the HTTPS loopback listener and restart the tunnel client in OAuth mode. The existing tunnel ID stays the same. Choose **OAuth** when creating the private plugin. The [Auth0 setup guide](docs/auth0-mcp.md) includes the callback and restart steps.

### Authenticated HTTPS alternative

If Secure MCP Tunnel is unavailable or per-user authorization is needed, run the same MCP-only listener in OAuth mode behind an HTTPS reverse proxy. Keep the AQ REST listener private and do not proxy it through the public MCP domain.

1. Configure an [OAuth provider compatible with ChatGPT and MCP](https://developers.openai.com/plugins/build/auth). Enable authorization code with PKCE and a supported registration method for ChatGPT (CIMD, supported dynamic registration, or a compatible pre-registered client). Use the redirect URI shown by the ChatGPT setup flow. Register a dedicated OAuth client so AQ can pin its client identifier. Configure the API resource identifier to be the exact public MCP URL. Issue short-lived **RS256 JWT access tokens** with that URL as their audience, the exact configured issuer and the individually mapped user subject, and `aq:agent` in the space-delimited `scope` claim. Limit provider admission to explicitly authorized users; active AQ membership remains mandatory. Enable refresh access if desired.
2. Set the following on the MCP service. Match the issuer string in the token exactly, including any trailing slash. Use a private secret store for the existing AQ service credentials and keep `API_URL` pointed at the private AQ REST listener.

   ```dotenv
   MCP_AUTH_MODE=oauth
   MCP_RESOURCE_URL=https://mcp.example.com/mcp
   MCP_OAUTH_ISSUER=https://auth.example.com/
   MCP_OAUTH_JWKS_URL=https://auth.example.com/.well-known/jwks.json
   MCP_OAUTH_SUBJECT=AUTHORIZED_OPERATOR_SUBJECT
   MCP_OAUTH_CLIENT_ID=REGISTERED_CLIENT_ID
   MCP_OAUTH_OWNER_ID=AQ_OWNER_ACCOUNT_UUID
   ```

3. From `backend`, run `../.venv/bin/python -m uvicorn app.mcp.http:create_app --factory --host 127.0.0.1 --port 8765` on the proxy host. Forward only `/mcp` and `/.well-known/oauth-protected-resource/mcp` to it. Preserve the public `Host`, the incoming `Authorization` header, and the outgoing `WWW-Authenticate` challenge. Terminate TLS at the proxy, disable response buffering for MCP, rate-limit public requests, and keep both internal listener ports private. The MCP SDK serves protected-resource metadata. The provider hosts OAuth discovery, login, and token endpoints.
4. Add a private custom MCP server in ChatGPT with the public MCP URL and **OAuth**. Authorize through the provider and verify that the token permits the expected tools. Never reuse the AQ agent key or an owner session as a public credential.

### Verify the actual ChatGPT connection

Use a disposable project you are willing to change. In a new ChatGPT conversation with the plugin selected:

1. Read the project via MCP and confirm its ID and current version against AQ.
2. Submit a small update proposal with that version and a unique request key. Confirm that the project stays unchanged while the proposal is pending.
3. Sign in to AQ as owner, review the proposal, and approve it in **Agent approvals**.
4. Ask ChatGPT to read the project again. Confirm the saved value and incremented version, then check the proposal decision and Activity in AQ.

Local protocol and service tests do not verify the ChatGPT account connection. Mark it verified only after this walkthrough succeeds.

## PostgreSQL

Set `POSTGRES_PASSWORD` in your shell, then run `docker compose up -d postgres`. Change `DATABASE_URL` in `backend/.env` to your connection string, URL-encoding the password where required:

```text
postgresql+psycopg://aq:YOUR_ENCODED_PASSWORD@localhost:5432/aq_workspace
```

Run migrations and bootstrap against the selected database. Changing the URL does not copy SQLite data. Tests support a disposable PostgreSQL target through `AQ_TEST_DATABASE_URL`; never use a real database because test fixtures recreate tables. See the production runbook for the SQLite import procedure.

## Checks

```bash
cd backend
../.venv/bin/python -m pytest -q
../.venv/bin/python -m alembic check
cd ../frontend
npm run build
npm run test
```

Backend tests use an isolated temporary database and synthetic accounts.

## Assumptions and limits

- Capacity spreads open task estimates evenly across weekdays between start and due dates. Undated tasks and weekend-only schedules count as unscheduled effort. Holidays, leave, and individual calendars are future work.
- A task starts or finishes only once its prerequisites are done. A prerequisite cannot be reopened while dependents are active or done.
- Dependencies and milestones stay within a project. All projects share team capacity.
- Scopes use draft/review/confirmed states; they are not signed client commitments.
- Data reloads after actions or a page refresh. Live cross-user updates are not included.
- Login throttling is database-backed and owner sessions are revocable on sign-out. Native email verification and password recovery are implemented; real email delivery requires TLS SMTP configuration. Auth0 is for ChatGPT MCP only.
- Owner session tokens use sessionStorage and clear on sign-out. Deploy behind HTTPS; keep server credentials private.
- The first migration uses typed, validated JSON record envelopes. References are service-enforced rather than relational foreign keys. Dedicated domain tables can follow as workflows stabilize. Direct database writes are unsupported.
- Uploads, outbound notifications, embedded models, meeting action extraction, automatic scheduling, actual-cost accounting, and a standalone product module are future work.
- Reusable AQ skills have not been installed. Next stages are in `docs/roadmap.md`.

## Layout

- `frontend/src`: role-aware human interface and API client.
- `backend/app`: validation, shared services, auth, persistence, REST endpoints, MCP.
- `backend/migrations`: versioned schema.
- `backend/tests`: authorization and workflow coverage.
- `scripts`: local configuration and MCP smoke test.
- `docs`: architecture, roadmap, and agent working instructions.

This source package excludes `.env`, databases, QA credentials, virtual environments, and node_modules.


### Project and task comments
Project/task detail views include persistent, paginated plain-text threads with one level of replies. Authenticated owners and assigned members can post and change their own comments; viewers are read-only. Deletion leaves a tombstone and preserves replies; prior content remains in the private audit trail. Agent-authored comments are labeled **AQ Agent** and can only be created, edited or deleted through owner-approved proposals. Comment versions are independent of project/task versions. @mentions select active project-accessible members and persist private in-app notifications. Capacity records alone are not accounts.

Back up the database, then run `python -m alembic upgrade head` from `backend` before restarting REST and MCP. Additive revision `0004` creates the comments table and indexes without changing existing records. See [comments API and verification](docs/comments.md).


### Shared accounts and personal MCP
Revision `0005` preserves existing owner/data and adds active owner/member/viewer memberships, explicit project grants, one-use hashed invitations, issuer/subject identity mappings, explicit capacity links and private mention notifications. Members update only task progress/description/estimate/dates/acceptance criteria in assigned projects; workspace-wide capacity/costing/audit and all proposal decisions remain owner-only. All agent writes remain proposals, attributed to the initiating user and checked again on approval.

Settings separates owner member administration from **My ChatGPT connection**. Members use one shared endpoint and provider application, with their own OAuth authorization. Disabling personal agent access is immediate in AQ and does not remove the saved ChatGPT connection. All accounts use the native email/password page; invitation verification and password recovery require configured SMTP. The existing owner password remains. Email verification/recovery sends use configured TLS SMTP; automatic invitation delivery, mention emails, realtime push, public signup, new tenants and per-member runtime keys are not introduced. [Setup and acceptance](docs/auth0-mcp.md) · [exact permission matrix](docs/team-permissions.md). Live Auth0/ChatGPT configuration remains an external owner action; no live connection is claimed verified.


### Native accounts and recovery
Migration `0006` preserves credential hashes and marks OAuth-only accounts as needing verified password establishment. Owners, members and viewers share the native login page. **Forgot password?** provides neutral, rate-limited recovery; expiring one-use mail tokens are hashed, redemption is atomic, and password changes revoke human sessions without changing membership/grants or MCP identity links. Auth0 web-login routes are retired. Configure TLS SMTP and the trusted `PUBLIC_APP_URL` before production enrollment/recovery. [Native account setup and email acceptance checklist](docs/native-auth.md).

### Brevo transactional email

Brevo HTTPS delivery supports opt-in invitation emails, account verification and password recovery alongside SMTP. Migration `0007` adds persistent duplicate-send claims, invitation request receipts and a conservative free-tier budget. [Private setup, sender limitations and live acceptance](docs/brevo-email.md). Provider acceptance and inbox delivery are distinct; real delivery must be verified separately.

### Subtasks

Tasks support one level of real subtasks, owner-managed attachment/detachment, manual parent completion guards, grouped task lists, and leaf-only progress/capacity rollups. MCP changes remain owner-approved proposals. Apply migration `0008` before restarting with this code. See [subtask behavior, calculation and local rollout](docs/subtasks.md).

### Personal password settings

All active roles can use **Settings → Account → Change password**. Native password-setting flows share an 8–128 character policy with spaces allowed and no composition requirements. Show/Hide controls support password managers. Changing a password revokes all human sessions and requires sign-in again, without changing MCP OAuth links or workspace permissions. Existing passwords remain valid; no migration is required. See [native account documentation](docs/native-auth.md#passwords-and-personal-account-settings).

GitHub App integration: see [setup, permissions, implemented routes and limitations](docs/github.md). Optional and disabled by default; no live GitHub resources are created by the application setup.

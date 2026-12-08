# GitHub App integration

This local implementation adds selected-repository links, workflow runs, PR reviews/checks/merge status, task issue/PR links, issue creation/assignment, and a private in-app notification inbox. It does not push code, merge PRs, rerun workflows, administer repositories, send email notifications, or change AQ task status. Existing AQ native authentication and Auth0 MCP authorization remain independent.

## Register the App (manual, after review)

Create a **GitHub App**, not an OAuth App or personal access token. AQ changes no live GitHub configuration automatically. Use separate Apps for isolated environments when appropriate. Choose the account/organization that owns the intended repositories. Install using **Only select repositories**; AQ refuses new links to installations using All repositories.

For hosted AQ at `https://aq-hq.onrender.com`, use these implemented routes:

| Field | Exact value |
| --- | --- |
| Homepage | `https://aq-hq.onrender.com` |
| User authorization callback URL | `https://aq-hq.onrender.com/api/github/oauth/callback` |
| Webhook URL | `https://aq-hq.onrender.com/api/github/webhook` |
| Webhook content type | JSON |

Use the same origin as trusted `PUBLIC_APP_URL`. The callback and webhook paths are served by the existing `/api/` reverse proxy. For local identity authorization with the Vite proxy, the callback is `http://localhost:5173/api/github/oauth/callback` only when that is exactly `PUBLIC_APP_URL`. GitHub webhooks require a reachable HTTPS endpoint: loopback alone cannot receive them. Do not reuse the private OpenAI MCP tunnel as a GitHub webhook endpoint. Local manual refresh and mocked tests work without live webhooks. Do not expose a local server without a separate reviewed plan.

Keep user access-token expiration enabled. AQ requests `offline_access` with S256 PKCE, binds hashed OAuth state to the authenticated AQ session, and verifies the numeric user ID with GitHub's `/user` API. Device flow is not used. No installation setup callback is required: install manually, then choose the installation in AQ project details. Do not enable repository-wide access or add extra account/organization permissions.

### Minimum repository permissions

| GitHub App permission | Access | Purpose |
| --- | --- | --- |
| Metadata | Read (automatic) | Repository identity and installation selection |
| Issues | Read & write | List issues, eligible assignees, create issues |
| Pull requests | Read | Open PRs, requested users/teams, reviews and merge status |
| Actions | Read | Workflow-run status/conclusions |
| Checks | Read | PR head check runs |
| Commit statuses | Read | PR head combined status |

No Contents, Administration, Members, Workflows write, or other write permissions. GitHub triage/write/maintain/admin repository access is additionally required for AQ issue writes; read-only GitHub collaborators cannot create issues through AQ even if GitHub itself might allow it.

Subscribe to **Issues**, **Pull request**, **Pull request review**, **Workflow run**, **Check run**, **Check suite**, **Status**, and **GitHub App authorization** (revoked). GitHub sends installation and installation-repositories changes automatically; AQ handles both, plus ping. GitHub's `X-Hub-Signature-256` is checked over the original raw body before parsing. Delivery IDs are deduplicated transactionally. Old content events only mark a repository dirty: a canonical API fetch determines state. Deletion, suspension and repository removal fail closed and require owner relinking after access is restored.

## Private server configuration

| Variable | Value / handling |
| --- | --- |
| `GITHUB_ENABLED` | `false` by default; `true` only after complete configuration |
| `GITHUB_APP_ID` | Numeric App ID (not client ID) |
| `GITHUB_CLIENT_ID` | GitHub App client ID |
| `GITHUB_CLIENT_SECRET` | App client secret, private |
| `GITHUB_PRIVATE_KEY` | Downloaded RSA PEM; literal `\n` line separators or actual multiline PEM, private |
| `GITHUB_WEBHOOK_SECRET` | Independent random secret of at least 32 characters; same value in GitHub webhook settings |
| `GITHUB_TOKEN_KEY` | Dedicated Fernet key, private; keep stable across restarts |
| `PUBLIC_APP_URL` | Exact trusted AQ origin, HTTPS in production |

Do not put these values in frontend variables, Git, image build arguments, issue text, screenshots, logs or chat. On Render enter them in the existing web service's **Environment** privately, not in `render.yaml`. No separate worker, paid service or persistent local disk is required: the durable queue/cache lives in PostgreSQL. Store the PEM outside the repository. Local helper (no GitHub changes/network, no secret output):

```sh
.venv/bin/python scripts/configure_github.py
```

It prompts in your Terminal, preserves unrelated `backend/.env` values, writes atomically with mode 0600, and generates/preserves a dedicated encryption key. Never replace the encryption key casually: existing encrypted authorizations will become unreadable. For Render generate the key privately in a local secure terminal using `Fernet.generate_key()` and enter it directly in Render; do not send it to another person. Back up it and the App key securely, separately from database backups. Disabling `GITHUB_ENABLED` stops the worker and prevents provider-backed reads/writes.

Before enabling, publish the source yourself and run the existing production migration procedure from `production.md`: `python -m alembic upgrade head`, then `python -m alembic check`. Revision **0009** only creates GitHub tables; existing users, records, memberships, explicit Auth0 links and audit history are unchanged. No migration or account bootstrap runs implicitly on application startup. The initial GitHub release used revision 0009; current `/readyz` requires revision 0010 (see the release notes below). Do not bootstrap an existing database.

The SQLite→PostgreSQL copier now refuses nonempty GitHub tables rather than silently omitting credentials, losing links or replaying queued issues into a different environment. Migrating integration data requires a separately reviewed plan including App/environment identity, encryption key handling and outstanding command reconciliation. This does not affect ordinary in-place schema upgrades.

## Owner and user setup

1. Each active AQ user opens Settings → GitHub integration → **Link my GitHub identity** in the same tab as their native AQ session. Complete GitHub sign-in privately. AQ shows the GitHub login, verified numeric ID and current AQ user ID. The user must explicitly confirm the link. Matching email is never used. One GitHub identity cannot belong to two AQ accounts. Disconnect before selecting a different identity.
2. V1 deliberately discards refresh tokens. User tokens expire within eight hours: use **Renew GitHub authorization** and confirm the same identity again. Expired links cannot read private data or execute queued issues. Disconnect removes local authorization, pending flows and access; revoke the App separately in GitHub to invalidate its remote user authorization.
3. An owner with their own verified GitHub link opens project details → GitHub → **Link a selected repository**. Load their App installations, choose an installation using selected repositories, load its selected repos, choose the destination and link it. This queues initial sync; reload the view when complete. Unlinking is local and does not uninstall the App or remove issues.
4. Members/viewers still need current AQ project grants **and** their linked GitHub user's access to the selected App repository for every read. Viewers cannot create issues or task links. Suspension/removal revokes access immediately on subsequent requests. Installation alone never creates membership or project grants. Owners cannot bypass GitHub repository authorization.
5. Authorized members/owners select a repository and AQ task, title/body and eligible GitHub assignees in the issue form. The destination is shown before submission. GitHub status never drives task status. Existing issue/PR numbers can be linked from task details; their repository and task must belong to the same AQ project.

## Commands, proposals and retries

REST issue creation and approved MCP issue proposals use the same validation/outbox service. An owner approving a GitHub proposal must also have access to its repository. MCP supports `get_github_project`, `get_github_task_links`, `get_github_pull`, and `get_github_command`. Read `get_record_schemas` before preparing `github_issue/create` or `github_link/create`; each GitHub operation must be in a separate proposal. Agents cannot link identities, manage repositories, perform direct writes or approve proposals.

Approval atomically saves the approved proposal, audit entry and queued command. **Approved/queued is not created.** The worker rechecks the initiating user's active membership, agent identity, AQ project grants, GitHub rights, assignee eligibility, task version and repository configuration version before delivery. Changed versions fail safely; prepare a new reviewed request after confirming no issue was sent. A succeeded command includes its GitHub issue number and creates the task link. Creation uses short-lived, one-repository installation tokens; no installation token is stored.

The sender commits a durable `sending` claim before its one issue POST. An embedded `aq-command` marker supports reconciliation after a lost response/crash. A timeout/5xx/malformed successful response becomes **uncertain**, never an automatic resend. The worker scans issues for the exact marker; one match resolves success, otherwise it remains uncertain. Never click a fresh request/key to resolve an uncertain issue. Check GitHub privately and reconcile operationally before any manually reviewed new request; there is intentionally no “force resend” button. Rate-limit responses defer work using `Retry-After`/reset time (bounded); they are the only automatic POST retry category. Read calls/manual refresh surface sanitized categories. Provider bodies, tokens and claims are never logged.

The worker runs in the backend process every ten seconds while enabled. Durable work survives restarts. Render Free sleeps when inactive; sync and issue delivery pause while asleep, then resume when the service wakes. Webhook retries receive the same 202 on duplicate receipt. Check GitHub's webhook delivery log after initial setup; redeliver a failed delivery only after correcting the cause. No external service is provisioned by AQ.

## Notifications and bounded sync

In-app notifications cover individual review requests, changes requested (to the PR author), merged PRs and failed/timed-out/action-required workflows. Recipients use exact linked GitHub numeric IDs plus current AQ project access; display/mark-read additionally rechecks their current GitHub repository rights. Team-only review requests are shown on PRs but do not fan out to team members: that would require extra organization permissions, which V1 does not request. No emails or teammate messages are sent.

The project UI separates open pull requests from a collapsed “Recently closed / merged” section. Counts describe the synchronized snapshot, not the repository’s full history. Completed PRs show their merged/closed outcome and recorded results without implying pending reviews or mergeability checks.

Snapshots show the latest 100 issues, 30 workflow runs and up to 20 enriched PRs. All open PRs are listed up to the safe pagination ceiling (1,000; larger repositories report `pagination_limit` instead of claiming a complete sync). Load individual PR details for reviews/checks outside the enriched subset. Initial sync can create notifications for currently relevant/recent conditions; it is not a historical event replay. Webhooks coalesce and canonical reads avoid stale-event regression, but a transient state that changes again before sync may not produce a notice. GitHub mergeability can be unknown while GitHub computes it. These are provider snapshots, not a guaranteed real-time event stream.

## Local verification and live acceptance

Automated tests mock GitHub and use synthetic accounts. They cover permission boundaries, explicit PKCE linking/session binding, webhook signatures/delivery deduplication, canonical sync, private notification mapping, issue idempotency/rate limits/uncertain reconciliation, stale versions, task links and owner-only proposals. They do not establish a live GitHub connection.

After you explicitly authorize live setup, verify with a disposable repository/project: private identity linking → initial/manual sync → one human issue → eligible assignment → PR review request/changes requested/merge and workflow failure → linked recipient notification → access revocation → exactly one agent proposal → owner approval → successful command/task link. Do not perform this against teammates or production issues without authorization.

Official references used for implementation: [App permission matrix](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps), [App user authorization and PKCE](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app), [installation authentication](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation), [webhook signatures](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries).

### Removing an incorrect task link

In task details → **GitHub links**, choose **Remove link** beside the specific issue/PR and confirm. This removes only AQ's association; it does not delete the task, unlink the repository, or modify GitHub. Active owners/members need AQ project access, current GitHub authorization and repository write/triage rights, just as when adding links. Viewers and agents cannot remove links directly. The server checks the task version and records `github.task_unlinked` in audit history.

### Withdrawing pending agent proposals

MCP `withdraw_proposal(proposal_id, expected_version)` cancels only a pending proposal submitted by the exact same authenticated AQ user and agent identity. Read its version from `list_proposals`. Approval and rejection remain owner-only. A withdrawn proposal stays in history, cannot be approved, and never executes operations or queues GitHub work. Repeating the same withdrawal returns the terminal receipt without another audit entry. Withdrawal requires active membership and enabled agent identity, but does not require renewing GitHub authorization just to cancel previously submitted work. It returns no proposal contents. This does not bulk-withdraw proposals automatically.

After publishing this release and migrating to revision **0010**, use **Refresh tools** on the existing ChatGPT app to load `withdraw_proposal` (15 tools total). No additional GitHub App permissions are required.

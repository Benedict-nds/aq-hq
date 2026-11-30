# Native AQ sign-in, enrollment and recovery

Owners, members and viewers all sign in using their **own email and password** on the same green login page. Registration remains invitation-only. Auth0 is used only for ChatGPT MCP OAuth, not human AQ sign-in. The old `/api/auth/oauth/start`, `/callback` and `/session` routes return 410; old Auth0 web configuration is ignored. No live Auth0 tenant or registration has been changed.

## Configure email delivery

For Brevo HTTPS delivery, follow [the Brevo runbook](brevo-email.md). Alternatively use your existing SMTP provider; no provider was purchased or provisioned. Verify the sender/domain with that provider and enter credentials directly in private `backend/.env` or the host secret store. Never paste them in chat, commit them, or put them in frontend variables.

```dotenv
PUBLIC_APP_URL=http://localhost:5173
MAIL_PROVIDER=smtp
MAIL_FROM=aq@YOUR_VERIFIED_SENDER_DOMAIN
SMTP_HOST=YOUR_PROVIDER_HOST
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=ENTER_PRIVATELY
SMTP_PASSWORD=ENTER_PRIVATELY
PASSWORD_LINK_MINUTES=30
```

A private terminal-only setup helper is available from the repository root:

```sh
.venv/bin/python scripts/configure_email.py --provider gmail
# Or for another existing provider:
.venv/bin/python scripts/configure_email.py --provider smtp
```

It prompts for the SMTP credential without echoing it, changes only email settings/the trusted app origin, preserves existing AQ/MCP secrets and saves `backend/.env` with mode 600. It sends no email and does not change any AQ password. Restart AQ after saving. Gmail uses `smtp.gmail.com`, port 587 with STARTTLS, the full Gmail address as both sender and username, and a dedicated Google app password (where the account supports one), not the ordinary Google/AQ password. Google requires 2-Step Verification for app passwords and may restrict their availability. [Google app-password requirements](https://support.google.com/accounts/answer/185833).

For implicit TLS use `SMTP_SECURITY=ssl` and the provider's port (commonly 465). Plaintext SMTP and certificate-validation bypass are not supported. TLS certificates and hostnames are verified. Production `PUBLIC_APP_URL` must be the public HTTPS origin with no path/query/fragment/credentials. Links always use this configured URL, never a request Host header. Email capabilities are URL fragments (`/#reset=...`, `/#enroll=...`), so loading the page does not send the token in the HTTP URL; subsequent validation/redemption uses JSON POST bodies.

Default `MAIL_PROVIDER=none` sends nothing. Without a complete SMTP configuration, invitation verification is blocked and recovery returns the same unavailable response for every address. Existing owner passwords still work. Production verification/recovery also require configured delivery—there is no console, administrator-copy or manual-token bypass for proving email ownership.

Owners can inspect **Settings → Manage members → Email delivery** or owner-only `GET /api/workspace/email-status`. Diagnostics show only configuration availability, SMTP acceptance time and sanitized categories (`authentication_failed`, `recipient_rejected`, `connection_failed`, `provider_failed`, `delivery_failed`). No recipients, complete links, provider error text or credentials are returned. SMTP acceptance proves only that the server accepted the message, not inbox delivery. Do not label email delivery verified until the real mailbox flow succeeds.

## Invite and enroll

1. Owner creates a one-use invitation with role and project grants, copies the link, and shares it privately. Creating a link does **not** send an email.
2. Recipient opens `/#invite=...`, enters the invited email and requests verification. Invitation possession alone cannot create an account or set a password.
3. AQ sends a separate expiring verification link only to the invited address. The recipient opens it and sets/ confirms a unique 8–128 character password. The account and membership are activated only when that email token is redeemed successfully. The invitation is consumed atomically.
4. The person signs in with their personal email/password. Owners, members and viewers use the same form; roles/project grants still control every request.

Cancelled, expired or accepted invitations cannot enroll. Existing active accounts use Forgot password; suspended/removed members must be explicitly restored by an owner before recovery. Enrollment does not silently overwrite an existing membership or grant set. No public signup exists. Unlinked capacity records never become login accounts automatically.

## Recovery and OAuth-only accounts

Use **Forgot password?**, enter your own email, then follow the delivered link. The response is neutral for existing, nonexistent, suspended and removed accounts. For configured SMTP the UI says only that a link may arrive **if an eligible account exists and delivery succeeds**. Provider failures do not reveal account existence. When delivery is unavailable, it explicitly says no email was sent.

Existing OAuth-only members use this same verified recovery flow to establish a native password on the **same User ID**, preserving roles, grants, comments, approvals and issuer+subject links. No shared/default password is assigned. Native email verification never creates, merges, replaces or guesses an Auth0 identity. New native members who want ChatGPT authorization need an owner to explicitly link the intended verified Auth0 issuer+subject through the existing owner administration API described in `auth0-mcp.md`.

Passwords use the existing Argon2 implementation. Only SHA-256 token hashes are stored. Tokens expire after 30 minutes by default (configurable 5–60), are single-use and are bound to the exact email/account/invitation. Link checks do not consume tokens, so email scanners cannot consume them by opening the page. Password confirmation and validity are checked again at redemption. Successful reset consumes all outstanding account password links, revokes all human sessions and records a payload-free password-change audit entry. It never reactivates a membership or changes a role/project grant. MCP tokens/identity links and proposal-only agent authority remain independent and unchanged.

SQLite uses the workspace writer lock; PostgreSQL uses the shared advisory transaction lock plus token row locks. Conditional token consumption provides a single winner for concurrent redemptions. A stale membership, changed email, cancelled invitation or reused link aborts the transaction. Old owner hashes are preserved by migration `0006`; existing OAuth-generated unusable hashes stay disabled until verified recovery. No startup schema changes occur.

## Limits and operations

- Login: existing per-minute IP/account budgets (10/30).
- Recovery/verification request: 5 per IP and 3 per email per minute, separately namespaced.
- Link validation: 30 per IP and 10 per token per minute.
- Redemption: 10 per IP and 5 per token per minute. Failed attempts count; counters are database-backed and shared by workers.
- SMTP sends run after the neutral response through bounded background workers. No raw-link outbox is persisted. A service restart/provider failure may require requesting a new link; no automatic retry or durable mail queue is claimed. Failure diagnostics are owner-only. No teammate test emails were authorized or sent during implementation.
- Keep payload/query logging disabled at the app, proxy and provider integrations. Never add access logs containing reset URLs or request bodies. Private DB backups contain hashes and account data and must retain restricted permissions.
- Data-copy tools preserve users' local-password flags and hashes, memberships and OAuth links. They intentionally do not migrate temporary email tokens or operational delivery diagnostics; request fresh links after cutover.

## Verification checklist

Use an explicitly authorized mailbox only. Do not test by sending mail to teammates without authorization.

1. Configure TLS SMTP and trusted application URL. Confirm owner-only diagnostics show configured.
2. Invite the test address, request verification, inspect the actual mailbox, open the delivered link, set a personal password, and sign in. Verify only the invited role/projects are accessible.
3. Request recovery. Inspect the **delivered email**, open its actual link, choose a new password and sign in. Confirm the old password/session and reused/outstanding links fail.
4. Suspend the test membership and repeat recovery; it must not reactivate or send an eligible-account reset.
5. Confirm the original owner password/access still works and existing MCP OAuth identity mappings/agent approval boundaries remain intact.

Mocked SMTP and automated protocol tests are not real delivery verification. If credentials or an authorized mailbox are unavailable, report delivery as **unverified**.

## Passwords and personal account settings

All native password-setting paths use **8–128 characters**: invitation verification/enrollment, verified password establishment, recovery/reset, Settings → Account → Change password, initial-owner bootstrap and the owner rotation CLI. Spaces are preserved exactly. Uppercase letters, numbers and symbols are optional; there are no composition rules. Pasting, autofill and password managers are supported. Existing password hashes and login compatibility are unchanged; nobody is forced to change a password. The login form does not apply the new minimum retroactively. NUL characters are rejected.

Login and all password-setting fields start hidden and have labeled Show/Hide buttons. Toggling preserves the entered value, selection and input focus and never submits a form. Current-password and new-password autocomplete hints remain available to password managers.

Every active owner, member and viewer can change their **own** native password in Settings → Account. The account section is compact by default; **Change password** opens a responsive dialog. Cancel, close or Escape clears all fields/errors and returns focus to the trigger. Focus remains inside the dialog while it is open. During saving, dismissal is disabled until the request finishes so closing cannot imply cancellation of a password change. `POST /api/auth/password/change` takes only `current_password`, `new_password` and `password_confirmation`; an account ID is never accepted. Bearer-session authentication, active membership, shared rate limits and the existing workspace lock apply. Current password verification and hashing use the existing Argon2 service. A successful change revokes all human sessions, consumes outstanding reset tokens, records a password-free `account.password_changed` audit event, clears the browser session and requires sign-in again. Wrong-current-password errors leave the existing session usable. Users who have not yet established a native password must use the verified email recovery flow.

This endpoint is unavailable to MCP agents and cannot be included in proposals. Native password changes do not alter Auth0 passwords, explicit issuer/subject links, MCP authorization epochs, memberships, grants or owner-only proposal approval. Suspended/removed accounts remain blocked. No database migration is required for these policy and personal-settings changes. Restart the local backend to load the endpoint; no real account password needs to change during rollout or tests.

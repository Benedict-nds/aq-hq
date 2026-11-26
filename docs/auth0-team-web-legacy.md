> RETIRED WEB-LOGIN REFERENCE. AQ now uses native email/password sign-in. Do not provision the separate AQ Web client described below. Use `native-auth.md` and the current `auth0-mcp.md` instead.

# Shared AQ accounts and personal ChatGPT authorization

The application now supports individual accounts in one shared AQ workspace. Every user uses the **same tenant, MCP client, tunnel/HTTPS endpoint and backend**. No member needs an API key, runtime key, tenant or deployment. External changes below are **prepared only**: the live Auth0 tenant, deployed owner policy, tunnel and ChatGPT registration have not been changed. [Legacy owner-only setup](auth0-mcp-owner-legacy.md) is retained for rollback/context; do not follow its single-subject policy for the shared rollout.

Read [the exact permission matrix](team-permissions.md). AQ database membership/project grants are authoritative, independent of provider admission and OAuth scope. Auth0 login alone cannot grant workspace access.

## 1. Owner: migrate and preserve identity

1. Back up the existing database and private environment. Stop REST/MCP briefly for the upgrade. From `backend`, run `../.venv/bin/python ../scripts/backup_sqlite.py`, `../.venv/bin/python -m alembic upgrade head`, then `../.venv/bin/python -m alembic check`. Never point tests at actual data.
2. Revision `0005` creates one workspace, preserves existing IDs/records/comments/proposals/audit and backfills an active owner membership for the configured original owner. It migrates the previously **explicit** `MCP_OAUTH_ISSUER` + `MCP_OAUTH_SUBJECT` → `MCP_OAUTH_OWNER_ID` mapping only if the ID is exactly that owner. No email match creates OAuth authority. The original owner password remains usable.
3. For a new installation, migrations create the empty workspace; `python -m app.bootstrap` creates the configured initial owner plus membership. Bootstrap never restores a suspended/removed membership or overwrites credentials.
4. `MCP_OAUTH_SUBJECT` and `MCP_OAUTH_OWNER_ID` are legacy migration inputs, no longer runtime access selectors. Do not change them to impersonate a member. Identity mappings live in `oauth_identities` (exact issuer + subject, unique across accounts). If the existing owner mapping was absent, owner-only `POST /api/members/identity-link` accepts `{user_id, issuer, subject}` after the owner checks the exact verified Auth0 profile. A new subject with an existing email is rejected until an owner explicitly links it.

## 2. Shared Auth0 resources (owner performs these externally)

Reuse the intended tenant, existing MCP API and **ChatGPT OAuth Regular Web Application**. Keep RS256 signing, exact resource/audience, `aq:agent` scope, authorization-code + S256 PKCE and expected ChatGPT client ID. Keep public signup/DCR unnecessary for this setup. Preserve token endpoint authentication matching ChatGPT. Configure Resource Parameter Compatibility Profile if needed for MCP `resource`→audience; this tenant-wide switch needs review for unrelated apps. [Auth0 resource compatibility](https://support.auth0.com/center/s/article/mcp-audience-error-with-auth0)

Create/select **one separate AQ Web Regular Web Application** in the same tenant. It handles human sign-in and invitations using server-side code exchange + S256 PKCE. Use Authorization Code, token endpoint method Post, and the same intended login connection. The AQ web client secret belongs only in the backend/hosting secret store. The ChatGPT client's secret belongs only in ChatGPT's secure OAuth form. Neither belongs in source, frontend configuration or chat.

Local web configuration:

```dotenv
PUBLIC_APP_URL=http://localhost:5173
AUTH0_CALLBACK_URL=http://localhost:8000/api/auth/oauth/callback
AUTH0_WEB_CLIENT_ID=YOUR_AQ_WEB_CLIENT_ID
AUTH0_WEB_CLIENT_SECRET=ENTER_DIRECTLY_IN_PRIVATE_ENV
```

Add **exactly** `http://localhost:8000/api/auth/oauth/callback` to the AQ Web app's Allowed Callback URLs for this local setup. Use `localhost` consistently for the frontend and callback so the HTTP-only, same-site login cookies stay on the same host. Production values are `PUBLIC_APP_URL=https://YOUR_AQ_HOST` and `AUTH0_CALLBACK_URL=https://YOUR_AQ_HOST/api/auth/oauth/callback`; add that exact callback separately. No wildcard callbacks. Use HTTPS in production. Do not add the AQ callback to the ChatGPT client instead.

Keep MCP configuration server-side:

```dotenv
MCP_AUTH_MODE=oauth
MCP_OAUTH_ISSUER=https://YOUR_TENANT/
MCP_OAUTH_JWKS_URL=https://YOUR_TENANT/.well-known/jwks.json
MCP_OAUTH_CLIENT_ID=YOUR_SHARED_CHATGPT_CLIENT_ID
# Existing local-first tunnel:
MCP_RESOURCE_URL=https://127.0.0.1:8765/mcp
MCP_OAUTH_TUNNEL_ID=YOUR_EXISTING_TUNNEL_ID
# Or direct authenticated HTTPS: MCP_RESOURCE_URL=https://YOUR_AQ_HOST/mcp
# and MCP_OAUTH_TUNNEL_ID is empty.
```

The tunnel audience/personal setup endpoint is `https://api.openai.com/v1/mcp/YOUR_EXISTING_TUNNEL_ID`, as shown in Settings. The loopback URL is for tunnel transport/discovery, not a member's public setup address. Reuse the registered tunnel and its organization/ChatGPT workspace association. Keep its runtime key private with the operator. Continue the existing launcher/TLS settings documented in the legacy runbook; no new tunnel per member. Shared HTTPS deployment is the alternative when users cannot access the same registered tunnel/workspace.

## 3. Review and deploy the staged shared Login Action

`deploy/auth0-team-login-policy.js` is the reviewed staging artifact; `node --test deploy/auth0-team-login-policy.test.cjs` tests it. It does **not** modify the deployed owner-only Action automatically.

Configure Action settings `AQ_CHATGPT_CLIENT_ID`, `AQ_WEB_CLIENT_ID`, and optionally retain `AQ_AUTH0_OWNER_SUBJECT` as an exact, temporary original-owner admission exception. For every invited Auth0 user, an authorized Auth0 administrator must explicitly set **app_metadata** `aq_workspace_access: true` after checking the intended identity and invitation. Never trust user-editable `user_metadata`, and do not bulk-admit all tenant users. Require `email_verified: true`. Public self-registration in Auth0 does not create an AQ account or membership; AQ Web only enrolls through a valid invitation.

Deploy/attach the shared Action to Login / Post Login only after review. It protects both dedicated clients, requires verified identity and explicit provider admission, and requires a valid S256 challenge on authorization-code flows. Refresh transactions skip only the browser query check; admission and verification remain checked. Remove/replace the old owner-only Action from this flow during the controlled switch; leaving both attached would still deny teammates. Preserve the old version for rollback. No live deployment was performed here.

Provider admission is an additional gate, **not** AQ authorization. AQ validates RS256 signature, exact issuer/audience, expiry and expected client on every MCP request; it resolves issuer + subject to a verified user and active membership and rechecks agent access. A suspended/removed member or disabled identity fails on the next request with an otherwise-unexpired token. Members cannot supply a user ID header or inherit the owner's agent credential.

## 4. Invite and accept

Owner: Settings → Workspace administration → Manage members → create an invitation with verified identity email, role and explicit projects. Copy the one-time link and share it privately. No email is sent; no email provider has been configured. Tokens are random, expire in 48 hours by default (API supports 1–168), and only SHA-256 hashes are stored. The raw link appears only at creation. Cancel/reissue if lost. Cancellation, acceptance, membership changes and explicit capacity links are audited.

Member: open the invitation, choose **Accept invitation with workspace sign-in**, and authenticate with the invited, verified identity. Auth0's issuer/sub is verified cryptographically before acceptance; matching email alone cannot attach a new identity to an existing account. The callback consumes server-side OAuth state, checks S256/nonce and identity, atomically creates/activates the invited membership and grants, then hands the AQ session to the frontend without putting a session token in the URL. There is no public workspace signup endpoint.

Owners manage roles, projects, suspension/removal and capacity links in Settings. Team/capacity rows remain usable without linked accounts; linking one grants no access. The last active owner cannot be demoted/suspended/removed. Removed users can be explicitly restored by an owner or reinvited; suspended users can also be restored by an owner. Project/role changes invalidate in-flight internal delegations. Current permissions are rechecked at proposal approval.

## 5. Each member authorizes ChatGPT

In AQ Settings → **My ChatGPT connection**, copy the shared endpoint and open ChatGPT on the web. In the intended ChatGPT account/workspace, open Settings → Plugins (or Apps), use Add custom MCP server (or the administrator-approved existing registration), and select OAuth. For tunnels, select the existing registered tunnel where that option is supported. Reuse the shared client configuration; teammates must never receive runtime keys or the backend agent credential. An administrator may need to share/approve the custom integration for that workspace.

The ChatGPT client callback is **different from AQ Web's callback**. Capture the exact URL shown by the actual ChatGPT OAuth setup, then allow it on the shared ChatGPT Auth0 client. The existing development setup previously captured `https://chatgpt.com/connector_platform_oauth_redirect`; preserve it, but do not assume a new registration uses it. OpenAI also documents connection-specific callbacks. Add only the actual exact value, no fabricated ID/wildcard. Enter any ChatGPT client secret directly in that secure form. [Official authentication/callback/PKCE guide](https://developers.openai.com/plugins/build/auth)

Each person signs into Auth0 with their own admitted, verified, invited identity. A visible integration or discovered tool list does not prove a functioning connection. Settings distinguish shared configuration readiness, personal identity readiness, activity, historical verified read-back and disabled access. Evidence is separated by user, identity, shared endpoint/client/issuer configuration. It never proves present availability.

**Disable my agent access** blocks that user's agent immediately in AQ, including approval of pending proposals. Human access remains. Re-enabling restores access under current permissions; existing provider tokens may work again. `POST /api/integration/revoke` additionally disables the user's mapped identities; an owner must explicitly restore a mapping. AQ cannot delete ChatGPT's saved connection or revoke refresh tokens held by Auth0/ChatGPT. Remove the saved connection in ChatGPT and revoke the Auth0 grant there if complete provider-side disconnection is desired. No fictional one-click connection API is implemented.

## Platform prerequisites and limitations

Custom integration availability depends on the current ChatGPT plan, enabled developer/custom-MCP features, organization/workspace policy and the registered tunnel's allowed workspace. Verify these in the intended account; the application cannot infer plan eligibility. Current official instructions say account/workspace policy applies to custom servers. [OpenAI connect/test guide](https://developers.openai.com/plugins/deploy/connect-chatgpt), [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). We did not inspect or change external account entitlements. If members cannot select the registered tunnel, use an administrator-approved shared registration or the documented direct authenticated HTTPS endpoint; do not give members runtime keys.

Standards reviewed: [MCP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization), [Auth0 access-token validation](https://auth0.com/docs/secure/tokens/access-tokens/validate-access-tokens), [Auth0 authorization code + PKCE](https://auth0.com/docs/get-started/authentication-and-authorization-flow/authorization-code-flow-with-pkce). Provider/plan setup and actual browser exchanges remain external acceptance steps.

## Acceptance checklist

1. Owner: confirm original data and account; invite two test members to different disposable projects, plus a viewer. Confirm last-owner safeguards and explicit capacity linking.
2. Members: accept using their own verified identities; confirm other projects/direct IDs, capacity/costing/audit and member administration are inaccessible. Viewers cannot update tasks or comment.
3. Collaborate: mention only eligible project members, check the recipient's inbox and read state; delete a parent and confirm replies remain. No outbound email is sent.
4. In each member's ChatGPT: read a permitted disposable task → submit a version-bound update proposal → **owner approves in AQ** → ChatGPT reads the new value/version. Ensure another member's settings do not inherit that evidence.
5. Suspend/remove a member or disable agent access; retry with the existing token and confirm the next request is blocked. Confirm pending proposals cannot bypass changed permissions.

Do not mark the live integration verified until step 4 succeeds for a real member. Local protocol/tests use synthetic identities only and do not satisfy that acceptance.

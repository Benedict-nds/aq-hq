# Auth0 for ChatGPT MCP only

AQ humans now use the same **personal email/password** login page, with invitation-only email verification and native password recovery. See [native account setup](native-auth.md). Do not create an AQ Web Auth0 application or enter its client secret. `/api/auth/oauth/start`, `/callback` and `/session` are retired (410). This does not change the shared MCP endpoint or its independent OAuth authorization. The live Auth0 tenant, Action, tunnel and ChatGPT registration have not been modified.

## Preserve existing MCP resources

Reuse the intended tenant, RS256 MCP API, `aq:agent` scope, shared ChatGPT OAuth client, exact callback and existing tunnel (or authenticated HTTPS endpoint). Members do not need their own tenant, runtime key, API key or deployment. The shared endpoint appears under **Settings → My ChatGPT connection**.

```dotenv
MCP_AUTH_MODE=oauth
MCP_OAUTH_ISSUER=https://YOUR_TENANT/
MCP_OAUTH_JWKS_URL=https://YOUR_TENANT/.well-known/jwks.json
MCP_OAUTH_CLIENT_ID=YOUR_SHARED_CHATGPT_CLIENT_ID
# Local-first, existing tunnel:
MCP_RESOURCE_URL=https://127.0.0.1:8765/mcp
MCP_OAUTH_TUNNEL_ID=YOUR_EXISTING_TUNNEL_ID
# Direct HTTPS alternative: https://YOUR_HOST/mcp with an empty tunnel ID.
```

The tunnel-facing setup/audience URL is `https://api.openai.com/v1/mcp/YOUR_EXISTING_TUNNEL_ID`; loopback is only transport/discovery. Keep the tunnel runtime key private with its operator. Preserve TLS/launch settings from the existing private launcher; do not inject the backend AQ credential into ChatGPT. The ChatGPT client secret belongs only in ChatGPT's secure OAuth form, never in AQ frontend code, source or chat. Server signing/agent credentials remain separate and private.

AQ validates token signature, exact issuer/audience, expiry, scope and expected client, then resolves **issuer + subject** to an explicitly linked user with an active membership. The user's current grants and agent-enable flag are rechecked on every request and again at approval. Even an owner's agent cannot approve/reject proposals. [Permission matrix](team-permissions.md).

## Link individual accounts explicitly

Existing OAuth identities remain mapped to the same User IDs after native password enrollment/reset. Password recovery never creates or merges OAuth mappings based on email. New native accounts initially have no Auth0 mapping. If they want personal ChatGPT access:

1. The owner checks the exact intended, verified Auth0 profile and its issuer/subject. Provider admission must be explicit; a valid tenant login alone grants no AQ access.
2. Using the existing owner-only administration API, link `{user_id, issuer, subject}` via `POST /api/members/identity-link`. Use the exact configured issuer and Auth0 User ID. An identity already assigned to another account is rejected. No email-only linking is performed. An owner may explicitly restore a disabled mapping after review.
3. Admit only intended people in the provider's policy. The staged `deploy/auth0-team-login-policy.js` still requires explicit `app_metadata.aq_workspace_access: true` (or the exact legacy owner exception), `email_verified: true`, and S256 PKCE for the shared ChatGPT client. The old optional AQ Web client setting in that staged artifact is legacy; AQ does not accept its web-login callbacks. Review provider changes before applying; no live Action has been changed here.

Suspension/removal, disabled mapping or personal agent disabling blocks the next MCP request even with an unexpired provider token. Human password recovery does not restore a membership, change roles/grants, enable agent access or change OAuth links.

## Personal ChatGPT setup

Use the intended ChatGPT account/workspace on the web. Open Settings → Plugins (or Apps), choose the administrator-approved existing integration or custom MCP server setup, and authorize with **your own** explicitly mapped Auth0 identity. For supported tunnel setup, select the existing registered tunnel. Account/workspace policy must permit the shared registration. Do not create duplicate registrations unnecessarily.

Capture the **exact** callback from the actual ChatGPT OAuth setup and allow it on the shared ChatGPT client. The prior development registration captured `https://chatgpt.com/connector_platform_oauth_redirect`; preserve it, but do not assume a different registration uses the same callback. Do not substitute an AQ callback or invent a callback ID. Keep authorization-code + S256 PKCE and the token endpoint authentication method matching ChatGPT. [Official authentication/callback guide](https://developers.openai.com/plugins/build/auth), [connect/test instructions](https://developers.openai.com/plugins/deploy/connect-chatgpt), [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

Settings separates configuration readiness, the user's identity mapping, authenticated activity, historical verification and disabled access. Multiple explicit identities cannot expose another user's evidence. Disabling/revoking in AQ does not remove ChatGPT's saved connection or revoke provider-held refresh tokens; remove/revoke those separately in ChatGPT/Auth0 if desired. No one-click connect API is invented.

## Acceptance

Verify with two members assigned to different disposable projects. Each signs into AQ natively, authorizes their own ChatGPT, reads a permitted record, submits a version-bound proposal, pauses for an owner to approve in AQ, then reads back the saved value/new version. Confirm inaccessible projects and approval tools remain denied. Disable/suspend a member and retry using the existing provider token.

Do not claim the live ChatGPT connection verified until that real read → proposal → owner approval → versioned read-back succeeds. Local tests/discovery/tunnel health do not satisfy it. Native SMTP delivery also needs its separate authorized mailbox acceptance test; mocked sends prove neither real inbox delivery nor ChatGPT authorization.

## Diagnose a stalled Connect

See [the captured live diagnosis and safe reproduction steps](oauth-connection-diagnosis.md). Auth0 API authorization is separate from AQ identity membership: inspect the shared client’s **user-delegated** API grant for `aq:agent`, without enabling machine-to-machine access or blanket allow-all. Review the exact current state before applying external changes. Do not restart AQ repeatedly when the callback error occurs before any tunnel command.

The owner’s live Google-identity workflow was verified on **26 November 2026 at 14:36:38 UTC**: project read v1 → pending description-only proposal → human owner approval → OAuth MCP read-back v2. See [the verification receipt](oauth-connection-diagnosis.md#final-live-verification-receipt). This is historical evidence for that identity/binding, not a claim that every member or future connection is verified.

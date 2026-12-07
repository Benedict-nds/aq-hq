# Live ChatGPT OAuth diagnosis — 26 November 2026

Status: **live end-to-end workflow verified on 26 November 2026 at 14:36:38 UTC**. The historical investigation below is retained as evidence; the final receipt supersedes its earlier pending/unverified states. Verification proves the completed workflow, not perpetual availability.

## Captured evidence

- Existing development app: `asdk_app_6b057fb98a108191ad82806f435d0de8`, version `asdk_app_v_6b057fb98a18819199a9515a50a9f820`. Reused; no duplicate created.
- REST and OAuth MCP processes started 26 November at 10:31 UTC. No backend Python source or private environment file was newer at inspection. Both run from this checkout's backend. REST readiness passed, MCP rejects unauthenticated requests with 401 and advertises protected-resource metadata.
- Existing tunnel client started 24 November at 11:32 UTC, version 0.0.21; destination observed in metrics is TLS loopback port 8765. Live/ready passed. Polling continued during the attempt; historical error counters alone do not prove a current failure.
- Current canonical token audience is `https://api.openai.com/v1/mcp/tunnel_6b04746c2cb88191a4e3b325f80482b9`. Local transport/resource discovery is `https://127.0.0.1:8765/mcp`; ChatGPT's stored discovery advertises the canonical tunnel resource, not loopback.
- Issuer: `https://dev-dsqpaajjp7cgc1fn.us.auth0.com/`; authorize `/authorize`, token `/oauth/token`, JWKS `/.well-known/jwks.json`. ChatGPT's saved metadata matches. `aq:agent` is the default API scope. Discovery advertises S256 and ChatGPT marks PKCE required.
- Existing explicit issuer+subject owner mapping is enabled. The linked AQ user is verified, an active owner, and agent-enabled. Native test viewers are not silently linked by email.
- Settings Connect stayed disabled after reload. The existing app's detail page offered **Continue connecting app**. With explicit action-time confirmation, one controlled attempt was made at **2026-11-26T11:19:01Z**.
- Browser Network showed `/backend-api/aip/connectors/links/oauth/callback` returning **400 Bad Request**. Safe response: `OAuth failed: invalid_request - Client "RHFgLq00Ny9x3rM3b9m7cJ1IAdNjq7FO" is not authorized to access resource server "https://api.openai.com/v1/mcp/tunnel_6b04746c2cb88191a4e3b325f80482b9".` No codes, tokens, cookies, state or session-bearing URLs are recorded here.
- Tunnel enqueued/polled commands stayed **20 → 20** while poll cycles advanced **2850 → 2856**. The MCP log contained the investigator's challenge/discovery requests, not a live initialization from this Connect attempt. The failure therefore precedes forwarding to AQ.

The evidenced failure is Auth0 denying the OAuth client access to the requested API. Authenticated dashboard inspection subsequently confirmed that this exact client/API pair had **no per-app user-delegated grant**, with 0 / 1 permissions. With explicit owner approval, a user-delegated grant was created and only `aq:agent` selected and saved. Auth0 then showed **1 / 1** user-delegated permissions, **0 / 1** Client and **0 / 1** Anonymous permissions; Always grant all permissions remained off. This is not evidence of a platform outage, password failure or broken MCP business services.

## Approved external correction

In the intended tenant, inspect **Applications → APIs → existing AQ MCP API → Application Access**, or the ChatGPT application's **APIs** tab. Compare the exact API identifier and client ID above.

If user access requires per-app authorization and this grant is missing, prepare **User-Delegated Access → Authorized** for this one ChatGPT client with only `aq:agent`. Keep client/M2M access unauthorized. Do not select All/current-and-future scopes, grant Management API access, enable client credentials, relax PKCE, change membership grants, or create another registration. Do not apply until the owner reviews the concrete existing state and proposed change.

Equivalent grant shape (applied through the dashboard, not by executing this JSON):

```json
{
  "client_id": "RHFgLq00Ny9x3rM3b9m7cJ1IAdNjq7FO",
  "audience": "https://api.openai.com/v1/mcp/tunnel_6b04746c2cb88191a4e3b325f80482b9",
  "subject_type": "user",
  "scope": ["aq:agent"]
}
```

Update an existing user grant rather than duplicating it. If the API policy is deny-all or the API identifier differs, stop and review that separate change. Do not use a blanket allow-all workaround.

The authenticated dashboard confirmed **Client Secret (Post)** and the callback allowlist `https://chatgpt.com/connector_platform_oauth_redirect`. The existing AQ MCP Login Policy was listed DEPLOYED, Node 22, and its editor reported up to date. Full code/version/trigger attachment and Auth0 event details remain unaudited because browser capture became unreliable. No Action was changed. The earlier runbook recorded `https://chatgpt.com/connector_platform_oauth_redirect`, but the actual current registration remains authoritative. Do not assume or change it from memory. The captured error is earlier than token exchange and does not establish a client-secret problem.

## Native login versus MCP identity

AQ native invitation enrollment/reset creates or updates a local password account. It never links Auth0 by email. An owner must inspect the intended verified provider profile, then explicitly link its exact issuer and subject to an active AQ User ID through `POST /api/members/identity-link`. Duplicate ownership is rejected and the change is audited. The MCP verifier checks RS256 signature, issuer, audience, expiry, client, scope, linked identity and current membership/agent enablement. Business services recheck permissions. Agent writes remain pending proposals; only an owner can approve/reject in AQ.

## Safe reproduction if browser diagnostics become unavailable

1. Open the existing app in the intended signed-in ChatGPT workspace. Open Chrome DevTools → Network, enable Keep log, clear the request list. Do not export a raw HAR.
2. Record UTC time and click Continue connecting once after action-time confirmation. Filter `oauth` or `/backend-api/aip/connectors`.
3. Inspect the failing request's method, origin+path, status, safe Response error/message, and response request-ID if available. Compare callback and token-exchange stages; do not infer that lack of a login page means Auth0 was never contacted.
4. Never copy request headers, Cookie/Authorization, raw payloads, Location URLs, query strings, authorization code, state, PKCE verifier, tokens, client secret, or session identifiers. A sanitized HAR can still contain sensitive payloads/URLs; inspect/redact locally before sharing anything.
5. Compare tunnel commands/poll timestamps, payload-free MCP telemetry, and Auth0 Monitoring logs in the same UTC interval. Use error type, description, client and audience only. If no upstream request is present, investigate browser/ChatGPT launch before restarting AQ.

## Checks

- 16 focused MCP/membership tests passed.
- 14 staged Auth0 policy tests passed; this does not prove the deployed policy matches.
- No services restarted for this diagnosis. The sole approved live change was the exact existing client’s AQ MCP user-delegated `aq:agent` grant. No Client/M2M/Anonymous grant, Action, callback, credential, identity mapping or AQ membership was changed. No proposals approved, no push/deployment/purchase.
- This directory has no Git metadata; preserve existing work directly rather than claiming a clean Git diff.

## Official references

- [OpenAI authentication and exact callback rules](https://developers.openai.com/plugins/build/auth)
- [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- [MCP authorization specification](https://modelcontextprotocol.io/specification/latest/basic/authorization)
- [Auth0 API access policies](https://auth0.com/blog/developers-guide-api-access-policies-auth0/)
- [Auth0 client grants](https://auth0.com/docs/get-started/applications/application-access-to-apis-client-grants)
- [Auth0 PKCE enforcement](https://support.auth0.com/center/s/article/Enforce-PKCE-with-Actions)
- [Auth0 post-login event fields](https://auth0.com/docs/actions/reference/post-login/post-login-event-object)

## Post-fix attempt

At **2026-11-26T11:36:17Z**, after a second explicit action-time authorization, Continue connecting app was clicked once. Browser Network showed the ChatGPT `/backend-api/aip/connectors/links/oauth` launch and the Auth0 **Welcome** sign-in page opened. The pre-login API authorization blocker is therefore resolved. Private owner sign-in and the callback/token exchange/MCP initialization still require verification; this is not end-to-end success. No AQ/tunnel restart was needed.

## Narrow diagnostic attempt — 11:47 UTC

Added payload-free OAuth rejection diagnostics in `backend/app/mcp/http.py`. Events contain UTC timestamp, server-generated request ID, response status, credential-presence boolean and a fixed category. No tokens, headers, claims, subjects, emails, exception messages or URLs are logged. The focused sanitized-diagnostics test passed (one test); no full suite was run. Only the OAuth MCP listener was reloaded, keeping REST and the tunnel unchanged.

The single requested attempt produced:

- UTC: **2026-11-26T11:47:36.918552Z**
- Request ID: `c590d4cac8dc43e082b1afc9ce912365`
- HTTP: **401**
- Credentials present: **true**
- Exact rejection category: **`identity_unlinked`**

This category is emitted only after RS256 verification and issuer/audience/expiry/required-claim/client validation, when no explicit OAuthIdentity row matches the validated issuer and subject. It is not an absent-credential failure or evidence of a bad signature/audience. No authenticated workspace access was granted. The log intentionally does not expose the token's subject. Matching Auth0 event details were not re-inspected in this narrowed run; no claim is made that the new identity was confirmed from Auth0 logs.

Stop after diagnosis. Proposed smallest fix: verify the intended Auth0 profile by exact issuer and User ID. Prefer signing in with the already-linked owner identity. If a different identity is intentionally required, prepare an explicit owner-reviewed identity link to the existing AQ owner, without email-only linking, membership/grant changes, or broadening provider admission. Do not apply a new identity link or alter the Action without review. Do not repeat Connect until that decision is made.

## Exact identity comparison

Auth0 login event at 2026-11-26T11:37:00.909Z for the shared ChatGPT client identifies the Google social subject `google-oauth2|103004949632035552073`. AQ’s enabled owner link remains issuer `https://dev-dsqpaajjp7cgc1fn.us.auth0.com/`, subject `auth0|6b0555259cf21812bd802abb`, user ID `a660373c-46f7-41ee-b5bb-8d78c3da074a`. These subjects differ. Email is not used to infer equivalence or change links. No identity or membership correction has been applied.

The exact linked subject was subsequently looked up in the intended Auth0 tenant. Its profile is the existing `havorabrahams@gmail.com` Username-Password-Authentication account. The Google social profile with the same email is a different identity. The selected recovery is reconnecting through the existing Auth0 password account, without creating/replacing an AQ identity link or changing roles. A single private reconnect attempt is pending.

## Final live verification receipt

- The owner explicitly approved the Google identity through the temporary review page using the existing human AQ session. The owner-only API added issuer `https://dev-dsqpaajjp7cgc1fn.us.auth0.com/`, subject `google-oauth2|103004949632035552073` to AQ user `a660373c-46f7-41ee-b5bb-8d78c3da074a`.
- `identity.linked` was recorded at **14:26:48 UTC**, actor the signed-in owner. The original password-identity link remains enabled, and membership remains active owner. No email-only merge or role change occurred.
- One reconnect succeeded; authenticated OAuth MCP activity was recorded at **14:28:38 UTC**.
- ChatGPT read the disposable `AQ MCP verification project`, ID `9d7d2cef-c583-44bd-a807-2c1e9c6144e7`, at **version 1** through `get_record`.
- ChatGPT submitted one pending update proposal, ID `d2bfff76-57c9-4f17-b8bd-c3e5b6ca08c1`, expected version 1. It appended only `[OAuth verification 2026-11-26]` to the description and preserved all other fields.
- The owner approved the proposal in AQ at **14:35:01 UTC**. The saved record became **version 2**, and the audit trail identifies the human owner as approver. The agent did not approve it.
- ChatGPT performed a fresh OAuth MCP `get_record` read-back. The saved data and version exactly matched the approved proposal result, including the marker. AQ's per-identity evidence recorded `last_verified_at` **2026-11-26T14:36:38.514540Z** and read version **2**.
- Temporary identity-review HTML/JS and their focused tests were archived privately under `.venv/aq-backups/identity-review-completed-20261126/` and removed from the public frontend. No credential or token was copied into the archive.

The implemented fix was the reviewed user-delegated Auth0 `aq:agent` grant and the explicitly owner-approved issuer/subject link. Sanitized rejection diagnostics remain available. No authentication checks were relaxed, no roles or project grants changed, no agent approval authority was added, and no duplicate registration, push, hosting deployment or purchase occurred.

## Hosted production diagnosis — 30 November 2026

Target: `https://aq-hq.onrender.com/mcp`; existing registration `plugin_asdk_app_6b0df748e954819199a3df68896c2343`. This is separate from the previously verified local tunnel registration.

Auth0 log at **2026-11-30 22:25:53.164 UTC**, type `f` (Failed Login), identifies the existing AetherQore ChatGPT client `RHFgLq00Ny9x3rM3b9m7cJ1IAdNjq7FO` as not authorized for the resource server `https://aq-hq.onrender.com/mcp`. The API dashboard confirms per-app authorization and **0/1 user-delegated permissions** for this client/API pair. Reusing a client does not copy its grant from the local tunnel API to a new production API.

Sanitized request checks from that failed event: authorization-code flow; exact stable callback `https://chatgpt.com/connector_platform_oauth_redirect`; scope includes `aq:agent`; S256 PKCE; resource equals the production API identifier. No state, authorization code, challenge, token, cookie or client secret is retained here. Production protected-resource metadata returns the exact hosted resource, configured Auth0 issuer and `aq:agent`. The issuer discovery advertises the expected `/authorize`, `/oauth/token`, JWKS, S256 and `client_secret_post` support.

The evidenced blocker is **authorization at Auth0**, before a successful token exchange or authenticated MCP initialization. It is not evidence of AQ rejecting a bearer token, a broken identity link, a Render sleep outage or a platform outage. Missing-credential 401 discovery probes are expected and must not be classified as invalid bearer tokens.

The owner approved the smallest correction: on the existing production API, authorize **User-Delegated Access** for this one client with only **`aq:agent`**. Preserve unauthorized Client/M2M and Anonymous access, keep “Always grant all permissions” off, preserve the local API grant, and do not change issuer/subject mappings. The owner saved the approved grant manually after browser automation proved unreliable. The saved dashboard state was independently checked: **1/1 user-delegated**, **0/1 Client**, **0/1 Anonymous**, and **Always grant all permissions off**. One controlled Connect attempt was then requested on the existing production registration using the already-linked Google identity. The owner reported successful connection, and the existing production plugin page offered Try in chat. This alone does not establish hosted acceptance. One disposable project, `AQ hosted MCP verification project`, was saved through the production native-owner UI with description `Disposable production OAuth verification baseline.` Browser control then failed; the owner was given one production-only prompt to perform a real get_record read and submit one description-only proposal using request key `aq-hosted-oauth-verification-20261130`. The completed owner approval and versioned read-back are recorded below.

No code fix or deployment is required by this evidence. A successful grant or discovery response alone is not hosted verification. The actual hosted acceptance receipt and diagnostic limits are recorded below.

### Final hosted verification receipt — 30 November 2026

The existing production registration completed the actual hosted workflow after the approved per-app user-delegated grant was saved:

- Project: `AQ hosted MCP verification project`, ID `1d1e986a-dcca-48e7-843c-f1f9720c18ba`.
- Real production MCP `get_record` read: version **1**, description `Disposable production OAuth verification baseline.`
- Exactly one pending description-only proposal reported: `249525db-4a5e-4fb0-b2c6-aea1c6752424`, request key `aq-hosted-oauth-verification-20261130`, expected version **1**.
- The human owner reviewed and approved it personally in AQ. The agent did not approve a proposal.
- Fresh production MCP `get_record` read-back: version **2**, description `Disposable production OAuth verification baseline. [Hosted OAuth verification 2026-11-30]`. ChatGPT reported the saved update time as **22:52:41 UTC**.
- Independent production AQ Settings observation: **Verified**, configuration **Ready**, identity **Mapped**; last authenticated MCP request and last successful end-to-end verification both displayed **30 November 2026, 22:55 UTC** (UI minute precision).

This receipt applies to the hosted HTTPS resource, the existing production registration and the already-linked Google identity. It is distinct from the local tunnel verification. No duplicate app/API/tunnel/identity was created; no membership, project grant, issuer/subject link, local registration or native credential was changed. The disposable project remains as an audit/verification fixture. No additional proposal was requested during read-back.

No application code change or publication is required for this connection fix. Diagnosis and production setup documentation were updated locally; nothing was pushed or deployed.

### Diagnostic limits and expected probes

The root cause is evidenced by the exact Auth0 failed event and the matching missing per-app grant, followed by successful hosted acceptance after that grant alone was corrected. Raw Render/AQ historical logs and the deployed Action source were not independently retrieved during this focused run; no claims about their contents are made. The successful real flow establishes effective authorization, token exchange, token validation, mapped-record access and proposal execution, rather than relying on synthetic tokens or discovery alone. No Action, callback, PKCE policy, token verifier or client secret was changed.

One intentional unauthenticated `GET /mcp` probe at **22:38:35 UTC** returned **401** with the correct HTTPS protected-resource metadata challenge; request ID `4d8c8d6cfac7420385fa8239b8af8b30`. It was a missing-credentials discovery probe, not the 22:25 Auth0 failure and not evidence of a rejected bearer token. Do not use it to infer an invalid signature, audience or identity.

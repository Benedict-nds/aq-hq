# Auth0 for the private AQ tunnel

Auth0 runs the authorization server, login, and code exchange. ChatGPT runs the authorization-code flow with S256 PKCE. AQ uses the MCP SDK to publish protected-resource metadata and `WWW-Authenticate` discovery challenges. AQ validates the returned access token against Auth0’s signing keys before tool execution.

## Auth0 tenant and application

1. In [Auth0 Dashboard](https://manage.auth0.com/), select the tenant you intend to use for AQ. Under **Settings → Advanced**, enable **Resource Parameter Compatibility Profile** so Auth0 maps the MCP `resource` request parameter to its API audience. This setting is tenant-wide. A dedicated tenant avoids changing how unrelated applications handle resource requests. [Auth0 resource parameter compatibility](https://support.auth0.com/center/s/article/mcp-audience-error-with-auth0)
2. Under **Applications → APIs**, create the **AetherQore MCP** API with **RS256** signing. Use `https://api.openai.com/v1/mcp/YOUR_TUNNEL_ID` as the exact **Identifier**, without a trailing slash. Add the **aq:agent** permission under **Permissions**. The identifier is the public connector-facing resource URL OpenAI advertises through the tunnel. The local HTTPS endpoint remains on loopback. [Tunnel connector routing](https://github.com/openai/tunnel-client/blob/master/docs/connectors.md)
3. Under **Applications → Applications**, create a dedicated **Regular Web Application** for ChatGPT. Use the manually registered client in ChatGPT’s **OAuth → Advanced OAuth settings**. Set the Auth0 token endpoint authentication method to match the method shown by ChatGPT. For a confidential client using `client_secret_post`, select **Post** in Auth0. Pass any client secret directly into the ChatGPT OAuth configuration UI. AQ itself only needs the client ID. Limit grants to Authorization Code and optionally Refresh Token for offline access. Leave Dynamic Client Registration disabled for this setup. [OpenAI client configuration](https://developers.openai.com/plugins/build/auth) · [Auth0 confidential-client PKCE](https://support.auth0.com/center/s/article/combining-pkce-and-a-client-secret-for-auth0-applications)
4. In **User Management → Users**, select or create only the intended Auth0 login and copy its **User ID** as displayed, including the identity provider prefix, such as `auth0|`. This exact identifier is the access token’s `sub`. AQ does not infer authorization from matching email addresses. Enable the intended login connection on the ChatGPT application and limit the API grant to it.
5. Restrict the Auth0 application and require S256 by deploying the following **Login / Post Login** Action. Configure its `AQ_CHATGPT_CLIENT_ID` and `AQ_AUTH0_OWNER_SUBJECT` Action settings, then attach it to the login flow. AQ checks identity, client ID, and scope again at the resource server. [Auth0 PKCE enforcement](https://support.auth0.com/center/s/article/Enforce-PKCE-with-Actions)

   ```javascript
   exports.onExecutePostLogin = async (event, api) => {
     if (event.client.client_id !== event.secrets.AQ_CHATGPT_CLIENT_ID) return;

     if (event.user.user_id !== event.secrets.AQ_AUTH0_OWNER_SUBJECT ||
         event.user.email_verified !== true) {
       api.access.deny("This identity is not authorized for AetherQore.");
       return;
     }

     if (event.transaction?.protocol === "oauth2-refresh-token") return;

     const query = event.request?.query;
     if (query?.code_challenge_method !== "S256" || !query?.code_challenge) {
       api.access.deny("AetherQore requires S256 PKCE.");
     }
   };
   ```

## Private local settings

In the existing private `backend/.env`, add these values. Obtain the AQ owner account UUID from the command below. Match the tenant issuer **exactly** as listed in its OpenID discovery document, including the trailing slash. The Auth0 Dashboard lists the tenant domain as part of the application settings. Keep the existing internal agent credential and AQ owner credentials in the private environment.

```dotenv
MCP_AUTH_MODE=oauth
MCP_RESOURCE_URL=https://127.0.0.1:8765/mcp
MCP_OAUTH_TUNNEL_ID=YOUR_EXISTING_TUNNEL_ID
MCP_OAUTH_ISSUER=https://YOUR_TENANT_DOMAIN/
MCP_OAUTH_JWKS_URL=https://YOUR_TENANT_DOMAIN/.well-known/jwks.json
MCP_OAUTH_CLIENT_ID=CHATGPT_AUTH0_APPLICATION_CLIENT_ID
MCP_OAUTH_SUBJECT=OWNER_AUTH0_USER_ID
MCP_OAUTH_OWNER_ID=EXISTING_AQ_OWNER_UUID
```

From `backend`, print only the AQ owner’s account identifier:

```bash
../.venv/bin/python - <<'PY'
from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal
from app.models import User

with SessionLocal() as db:
    owner_id = db.scalar(select(User.id).where(
        User.email == settings().owner_email.strip().lower()
    ))
    if not owner_id:
        raise SystemExit("The configured owner account was not found")
    print(owner_id)
PY
```

The OAuth token admits the one mapped identity to MCP. The MCP server still calls AQ REST using the restricted agent credential. The OAuth token cannot be exchanged for an AQ owner session and cannot authorize approval or rejection.

## Local HTTPS and tunnel client

Keep AQ REST on `127.0.0.1:8000`. Stop the old static-bearer tunnel-client and MCP listener before switching. This releases ports 8080 and 8765 and removes the old authorization header injection.

Use a PEM TLS certificate and matching private key for `127.0.0.1`, issued by a locally trusted CA, or generate a dedicated loopback trust certificate with the example below. Store them under the ignored `.venv` directory and keep the private key mode `600`. The certificate is trusted only by the tunnel client using its additive CA bundle. The existing AQ checkout may already have these files.

```bash
# From aq-workspace1. Run certificate generation once.
mkdir -p .venv/aq-tunnel/tls
chmod 700 .venv/aq-tunnel/tls
(
  umask 077
  cd .venv/aq-tunnel/tls
  openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 \
    -keyout loopback.key -out loopback.pem -config /dev/stdin <<'CONF'
[req]
prompt = no
distinguished_name = dn
x509_extensions = tls
[dn]
CN = AQ MCP loopback
[tls]
basicConstraints = critical,CA:TRUE
keyUsage = critical,digitalSignature,keyEncipherment,keyCertSign
extendedKeyUsage = serverAuth
subjectAltName = IP:127.0.0.1
CONF
)
```

From `backend` start the OAuth-only MCP listener:

```bash
../.venv/bin/python -m uvicorn app.mcp.http:create_app --factory \
  --host 127.0.0.1 --port 8765 \
  --ssl-keyfile ../.venv/aq-tunnel/tls/loopback.key \
  --ssl-certfile ../.venv/aq-tunnel/tls/loopback.pem
```

In another terminal, run the client with the existing tunnel ID. Enter the OpenAI runtime key only at the hidden prompt. The client forwards ChatGPT’s OAuth bearer without adding an AQ bearer.

```bash
# From aq-workspace1
unset MCP_EXTRA_HEADERS MCP_DISCOVERY_EXTRA_HEADERS
export CONTROL_PLANE_TUNNEL_ID='YOUR_EXISTING_TUNNEL_ID'
printf 'Tunnel runtime key: '
read -rs CONTROL_PLANE_API_KEY
printf '\n'
export CONTROL_PLANE_API_KEY
export MCP_SERVER_URL='https://127.0.0.1:8765/mcp'
export MCP_OAUTH_DISCOVERY=auto
export MCP_OAUTH_TRUSTED_ORIGINS='https://YOUR_TENANT_DOMAIN'
export CA_BUNDLE="$PWD/.venv/aq-tunnel/tls/loopback.pem"
export HEALTH_LISTEN_ADDR='127.0.0.1:8080'
export LOG_HTTP_RAW_UNSAFE=false
tunnel-client doctor --explain
tunnel-client run
```

On the existing AQ checkout, `.venv/aq-tunnel/start-aq-tunnel` applies those settings from `backend/.env` and prompts for only the runtime key. Confirm `http://127.0.0.1:8080/readyz` returns ready and the control plane is polling. [Tunnel client TLS and OAuth discovery configuration](https://github.com/openai/tunnel-client/blob/master/docs/configuration.md)

## ChatGPT callback and verification

1. In the intended ChatGPT workspace on the web, select **Plugins → Add → Add custom MCP server → Tunnel**. Select the existing **AetherQore Workspace** tunnel and choose **OAuth**. Enter the Auth0 application client ID and the matching credentials in **Advanced OAuth settings**.
2. Copy the **exact** callback URI from the plugin OAuth configuration or management screen into **Auth0 → Applications → your ChatGPT app → Settings → Allowed Callback URLs** and save before connecting. ChatGPT can use `https://chatgpt.com/connector_platform_oauth_redirect` for issuers meeting its RFC 9207 requirements, or `https://chatgpt.com/connector/oauth/{callback_id}` for a connection-specific callback. Use the one actually shown for this connection, including the generated ID if present. Do not enter a wildcard, a sample callback ID, the tunnel URL, or an AQ callback. [OpenAI callback requirements](https://developers.openai.com/plugins/build/auth)
3. Create the private plugin, connect using the intended Auth0 account, and verify all ten tools (including comment reads). In ChatGPT, read **AQ MCP verification project** and submit an update proposal with its current version. The AQ owner must review and approve it inside AQ. Read the record again via ChatGPT and compare the updated value and incremented version.

## Production staging and diagnostics

The current development registration remains end-to-end **unverified** after a stalled Connect launch. The exact captured callback was `https://chatgpt.com/connector_platform_oauth_redirect` and was saved in Auth0; capture it again for any separate production registration. Do not delete or alter the existing tunnel to prepare hosting.

See [production operations](production.md) for a direct HTTPS deployment with a separate Auth0 resource/client and a staged, tested policy at `deploy/auth0-login-policy.js`. The policy preserves owner/email verification on refresh, bypassing only the browser PKCE query check for Auth0 refresh-token transactions. Refresh tokens and client secrets stay with ChatGPT/Auth0. `scripts/check_mcp.py` diagnoses discovery and optionally authenticated initialization without printing credentials; it cannot prove ChatGPT callback/token exchange or acceptance.

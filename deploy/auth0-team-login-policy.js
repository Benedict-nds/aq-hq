// STAGED ONLY. Review/set metadata for explicitly invited users; never user_metadata.
exports.onExecutePostLogin = async (event, api) => {
  const clients = [event.secrets.AQ_CHATGPT_CLIENT_ID, event.secrets.AQ_WEB_CLIENT_ID];
  if (!clients.includes(event.client.client_id)) return;
  if (!clients.every(value => typeof value === "string" && value.length > 0)) {
    api.access.deny("AetherQore authentication policy is incomplete."); return;
  }
  const stagedOwner = event.secrets.AQ_AUTH0_OWNER_SUBJECT;
  const admitted = (typeof stagedOwner === "string" && stagedOwner.length > 0 && event.user.user_id === stagedOwner)
    || event.user.app_metadata?.aq_workspace_access === true;
  if (!admitted || event.user.email_verified !== true) {
    api.access.deny("This verified identity is not authorized for AetherQore."); return;
  }
  // Provider admission never grants AQ membership or projects. AQ rechecks its DB.
  if (event.transaction?.protocol === "oauth2-refresh-token") return;
  const query = event.request?.query;
  if (query?.code_challenge_method !== "S256" || typeof query?.code_challenge !== "string"
      || !/^[A-Za-z0-9_-]{43}$/.test(query.code_challenge)) {
    api.access.deny("AetherQore requires S256 PKCE.");
  }
};

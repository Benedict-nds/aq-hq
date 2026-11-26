// Stage for a dedicated production ChatGPT client. Do not replace live secrets.
exports.onExecutePostLogin = async (event, api) => {
  if (event.client.client_id !== event.secrets.AQ_CHATGPT_CLIENT_ID) return;
  if (event.user.user_id !== event.secrets.AQ_AUTH0_OWNER_SUBJECT ||
      event.user.email_verified !== true) {
    api.access.deny("This identity is not authorized for AetherQore.");
    return;
  }
  if (event.transaction?.protocol === "oauth2-refresh-token") return;
  const query = event.request?.query;
  if (query?.code_challenge_method !== "S256" ||
      typeof query?.code_challenge !== "string" ||
      !/^[A-Za-z0-9_-]{43}$/.test(query.code_challenge)) {
    api.access.deny("AetherQore requires S256 PKCE.");
  }
};

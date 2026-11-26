const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const code = fs.readFileSync(__dirname + '/auth0-login-policy.js', 'utf8');
const context = { exports: {} };
vm.runInNewContext(code, context);
function event() {
  return { client: {client_id: 'synthetic-client'},
    secrets: {AQ_CHATGPT_CLIENT_ID: 'synthetic-client', AQ_AUTH0_OWNER_SUBJECT: 'auth0|synthetic-owner'},
    user: {user_id: 'auth0|synthetic-owner', email_verified: true},
    transaction: {protocol: 'oidc-basic-profile'},
    request: {query: {code_challenge_method: 'S256', code_challenge: 'a'.repeat(43)}} };
}
async function denied(e) {
  const reasons = [];
  await context.exports.onExecutePostLogin(e, {access: {deny: x => reasons.push(x)}});
  return reasons.length > 0;
}
test('verified mapped owner with S256 passes', async () => assert.equal(await denied(event()), false));
test('different subject denied even with verified email', async () => {const e=event(); e.user.user_id='other'; assert.equal(await denied(e),true)});
test('unverified email denied', async () => {const e=event(); e.user.email_verified=false; assert.equal(await denied(e),true)});
test('plain and absent PKCE denied', async () => {for(const q of [{}, {code_challenge_method:'plain',code_challenge:'a'.repeat(43)}]) {const e=event(); e.request.query=q; assert.equal(await denied(e),true)}});
test('malformed S256 challenge denied', async () => {const e=event(); e.request.query.code_challenge='short'; assert.equal(await denied(e),true)});
test('refresh skips only PKCE, preserving identity check', async () => {const e=event(); e.transaction.protocol='oauth2-refresh-token'; e.request.query={}; assert.equal(await denied(e),false); e.user.user_id='other'; assert.equal(await denied(e),true)});
test('unrelated application untouched', async () => {const e=event(); e.client.client_id='unrelated'; e.user={}; assert.equal(await denied(e),false)});

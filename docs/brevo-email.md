# Brevo transactional delivery

Use Brevo Free only. No paid plan, credits, domain purchase or automatic upgrade is authorized. Free includes 300 emails/day; unused allowance does not roll over. AQ conservatively reserves at most 250 messages/day (UTC); other Brevo sends also consume the provider allowance. This does not guarantee inbox placement.

## Account and sender

Verify the account email and register a sender in Settings → Senders, domains, IPs → Senders. Complete the sender verification code privately. A verified Gmail sender can use Brevo’s documented temporary transactional sender rewriting to a `t-sender-sib.com` address. Gmail cannot be domain-authenticated. This is a temporary fallback, not reliable long-term deliverability or proof of account activation. If Brevo requires an owned domain for this account, stop; do not purchase one. Transactional sending may require Brevo support activation. Confirm that sending is permitted before enabling AQ.

## Private configuration

Create a restricted API key: Transactional email **All**, all other resources **None**. Brevo has no narrower send-only permission in this category. Use an API key, not an SMTP key. Enter it only into the local hidden prompt:

```sh
.venv/bin/python scripts/configure_email.py --provider brevo
```

The helper preserves unrelated secrets, saves `backend/.env` with mode 600, sends nothing and changes no plan. Required values are `MAIL_PROVIDER=brevo`, verified `MAIL_FROM`, `MAIL_SENDER_NAME`, server-only `BREVO_API_KEY`, `BREVO_DAILY_LIMIT=250` and trusted `PUBLIC_APP_URL`. Production needs HTTPS. Never put the key in frontend variables, chat, logs or source control. Run migration `0007` and restart the backend after configuration. Auth0 remains exclusively for MCP authorization.

## Delivery semantics

The adapter posts plain-text messages to Brevo’s fixed HTTPS transactional endpoint. Invitation creation retains copy-link support and offers an explicit email option. Invitation request keys and persistent dispatch claims prevent duplicate submissions and background-job repeats. Email verification and recovery retain hashed, expiring, single-use capabilities; no raw token-bearing outbox is stored.

Only pre-acceptance connection failures or short explicit rate-limit responses are retried, at most once, with the same idempotency key. Timeouts after writing, server errors and ambiguous responses are recorded as uncertain and are not blindly retried. A crashed claimed job is not automatically replayed. Definite token-email failures invalidate that token; an uncertain send may still arrive, so its token remains usable until expiry. Request a fresh link if necessary. SMTP remains available as an alternative.

Owner-only email diagnostics show sanitized configuration/error/acceptance information. An API message ID means provider acceptance, not delivery. Brevo’s delivery event means the receiving server accepted the email, not that a person found it in their inbox. The user must confirm inbox receipt and complete password/verification entry themselves. Do not infer end-to-end success from mocked tests.

## Live acceptance

Send one authorized plain-text test first. Check its provider event without resending on uncertainty, then ask the recipient to confirm receipt. Separately exercise invitation → delivered verification → password establishment, and recovery → delivered reset → new password → login. Use a separately authorized unused test identity for new-member enrollment; never replace or repurpose the existing owner to force this test. No teammate sends without permission.

## Official references

- [Free allowance](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)
- [Gmail fallback and sender compliance](https://help.brevo.com/hc/en-us/articles/14925263522578-Comply-with-Gmail-Yahoo-and-Microsoft-s-requirements-for-email-senders)
- [Sender verification](https://help.brevo.com/hc/en-us/articles/208836149-Create-a-new-sender-From-name-and-From-email)
- [API-key permissions](https://help.brevo.com/hc/en-us/articles/40158285046930-About-API-key-permissions)
- [Transactional API](https://developers.brevo.com/reference/send-transac-email)

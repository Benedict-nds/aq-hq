"""TLS SMTP adapter. Never log recipients, bodies, provider errors or links."""

from email.message import EmailMessage
import logging
import re
import smtplib
import ssl
from threading import BoundedSemaphore
from .config import settings
from .db import SessionLocal, lock_workspace
from .models import EmailDeliveryStatus, EmailToken, now

slots = BoundedSemaphore(2)
log = logging.getLogger("aq.http")


def configured():
    s = settings()
    if not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", s.mail_from):
        return False
    if s.mail_provider == "brevo":
        return bool(s.brevo_api_key.get_secret_value())
    return bool(
        s.mail_provider == "smtp"
        and s.smtp_host.strip()
        and s.smtp_username
        and s.smtp_password.get_secret_value()
        and not any(c in s.smtp_host + s.smtp_username for c in "\r\n")
    )


def send(recipient, subject, body):
    s = settings()
    message = EmailMessage()
    message["From"] = s.mail_from
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    with slots:
        factory = smtplib.SMTP_SSL if s.smtp_security == "ssl" else smtplib.SMTP
        options = {"host": s.smtp_host, "port": s.smtp_port, "timeout": 10}
        if s.smtp_security == "ssl":
            options["context"] = context
        with factory(**options) as client:
            client.ehlo()
            if s.smtp_security == "starttls":
                client.starttls(context=context)
                client.ehlo()
            client.login(s.smtp_username, s.smtp_password.get_secret_value())
            refused = client.send_message(message)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)


def brevo_send(recipient, subject, body, dispatch_id):
    """Only retry explicit non-acceptance. Uncertain writes never blindly repeat."""
    import httpx
    from time import sleep

    s = settings()
    payload = {
        "sender": {"name": s.mail_sender_name, "email": s.mail_from},
        "to": [{"email": recipient}],
        "subject": subject,
        "textContent": body,
        "headers": {"idempotencyKey": dispatch_id},
    }
    attempts = 0
    with (
        slots,
        httpx.Client(
            timeout=httpx.Timeout(10, connect=5),
            trust_env=False,
            follow_redirects=False,
        ) as client,
    ):
        while attempts < 2:
            attempts += 1
            try:
                response = client.post(
                    "https://api.brevo.com/v3/smtp/email",
                    headers={
                        "api-key": s.brevo_api_key.get_secret_value(),
                        "Accept": "application/json",
                    },
                    json=payload,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempts < 2:
                    continue
                return "failed", "connection_failed", None, attempts
            except httpx.HTTPError:
                return "uncertain", "delivery_uncertain", None, attempts
            if response.status_code == 429:
                try:
                    wait = float(response.headers.get("Retry-After", "0"))
                except ValueError:
                    wait = 999
                if attempts < 2 and 0 <= wait <= 1:
                    if wait:
                        sleep(wait)
                    continue
                return "failed", "rate_limited", None, attempts
            try:
                data = response.json()
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            if (
                response.status_code == 201
                and isinstance(data.get("messageId"), str)
                and 0 < len(data["messageId"]) <= 254
            ):
                return "accepted", None, data["messageId"], attempts
            if data.get("code") == "duplicate_parameter":
                return "uncertain", "duplicate_unconfirmed", None, attempts
            if response.status_code >= 500 or 200 <= response.status_code < 300:
                return "uncertain", "delivery_uncertain", None, attempts
            code = (
                "authentication_failed"
                if response.status_code == 401
                else "permission_or_activation_required"
                if response.status_code == 403
                else "provider_rejected"
            )
            return "failed", code, None, attempts


def claim(source_id, purpose):
    from sqlalchemy import select
    from .models import EmailDispatch, EmailSendBudget, Invitation
    from time import time

    s = settings()
    with SessionLocal.begin() as db:
        lock_workspace(db)
        existing = db.scalar(
            select(EmailDispatch).where(
                EmailDispatch.source_id == source_id, EmailDispatch.purpose == purpose
            )
        )
        if existing:
            return None
        source = (
            db.get(Invitation, source_id)
            if purpose == "invitation"
            else db.get(EmailToken, source_id)
        )
        row = EmailDispatch(
            source_id=source_id,
            purpose=purpose,
            provider=s.mail_provider,
            state="sending",
        )
        db.add(row)
        db.flush()
        if (
            not source
            or source.expires_at <= int(time())
            or (
                source.cancelled_at or source.accepted_by
                if purpose == "invitation"
                else source.used_at
            )
        ):
            row.state = "skipped"
            row.failure_code = "source_unavailable"
        elif not configured():
            row.state = "failed"
            row.failure_code = "not_configured"
        elif s.mail_provider == "brevo":
            day = now().date().isoformat()
            budget = db.get(EmailSendBudget, day)
            if budget is None:
                budget = EmailSendBudget(day=day, reserved=0)
                db.add(budget)
            if budget.reserved >= s.brevo_daily_limit:
                row.state = "failed"
                row.failure_code = "daily_limit"
            else:
                budget.reserved += 1
        return row.id, row.state, row.failure_code


def deliver(token_id, recipient, link, purpose):
    """No token/link/body is persisted. A durable claim blocks duplicate jobs."""
    from .models import EmailDispatch

    claimed = claim(token_id, purpose)
    if not claimed:
        return
    dispatch_id, state, code = claimed
    message_id = None
    attempts = 0
    if state == "sending":
        try:
            if purpose == "invitation":
                title = "You are invited to AetherQore Workspace"
                body = f"An AQ owner invited this email address to their workspace. Open your invitation before it expires:\n{link}\n\nYou must separately verify this email and set your own password. If this invitation was unexpected, ignore it."
            else:
                title = (
                    "Verify your email and set your AQ password"
                    if purpose == "enrollment"
                    else "Set your AQ password"
                )
                body = f"{title}\n\nOpen this single-use link within {settings().password_link_minutes} minutes:\n{link}\n\nIf you did not request this, ignore this email. Nobody at AQ will ask you to share your password or this link."
            if settings().mail_provider == "brevo":
                state, code, message_id, attempts = brevo_send(
                    recipient, title, body, dispatch_id
                )
            else:
                attempts = 1
                send(recipient, title, body)
                state = "accepted"
        except smtplib.SMTPAuthenticationError:
            state, code = "failed", "authentication_failed"
        except smtplib.SMTPRecipientsRefused:
            state, code = "failed", "recipient_rejected"
        except (OSError, TimeoutError, ssl.SSLError):
            state, code = "uncertain", "connection_failed"
        except smtplib.SMTPException:
            state, code = "failed", "provider_failed"
        except Exception:
            state, code = "uncertain", "delivery_uncertain"
    try:
        with SessionLocal.begin() as db:
            lock_workspace(db)
            row = db.get(EmailDispatch, dispatch_id)
            (
                row.state,
                row.failure_code,
                row.message_id,
                row.attempts,
                row.updated_at,
            ) = state, code, message_id, attempts, now()
            status = db.get(EmailDeliveryStatus, "email")
            if status is None:
                status = EmailDeliveryStatus(id="email")
                db.add(status)
            status.last_attempt_at = now()
            if state == "accepted":
                status.last_accepted_at = now()
                status.failure_code = None
            else:
                status.last_failure_at = now()
                status.failure_code = code
                # A timeout may still deliver. Keep that capability usable until
                # expiry, but never retry the claimed job or assert acceptance.
                if state == "failed" and purpose != "invitation":
                    token = db.get(EmailToken, token_id)
                    if token and token.used_at is None:
                        token.used_at = now()
    except Exception:
        log.warning('{"event":"email_diagnostics_unavailable"}')
    if code:
        log.warning('{"event":"email_delivery_failed","category":"' + code + '"}')

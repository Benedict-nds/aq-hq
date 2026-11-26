"""One explicitly authorized, duplicate-guarded plain-text Brevo test. No secrets printed."""
from pathlib import Path
import os
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT / 'backend')
sys.path.insert(0, str(ROOT / 'backend'))
from app.config import settings
from app.db import SessionLocal, lock_workspace
from app.mail import configured, brevo_send
from app.models import EmailDispatch, EmailSendBudget, EmailDeliveryStatus, now
from sqlalchemy import select


def main():
    retry = sys.argv[1:] == ['--retry-authentication-failure']
    if not retry and sys.argv[1:] != ['--authorized-2026-11-26']:
        raise SystemExit('This command requires the explicit single-test authorization flag.')
    if settings().mail_provider != 'brevo' or not configured():
        raise SystemExit('Brevo is not configured; no email sent.')
    source = 'authorized-owner-test-20261126'
    with SessionLocal.begin() as db:
        lock_workspace(db)
        if retry:
            previous = db.scalar(select(EmailDispatch).where(EmailDispatch.purpose == 'test', EmailDispatch.source_id == source))
            if not previous or previous.state != 'failed' or previous.failure_code != 'authentication_failed' or previous.message_id:
                raise SystemExit('Retry requires a confirmed authentication rejection; no email sent.')
            source = 'owner-test-auth-retry-20261126'
        if db.scalar(select(EmailDispatch).where(EmailDispatch.purpose == 'test', EmailDispatch.source_id == source)):
            raise SystemExit('Test already claimed. Inspect its status; no repeat email sent.')
        day = now().date().isoformat()
        budget = db.get(EmailSendBudget, day)
        if budget is None:
            budget = EmailSendBudget(day=day, reserved=0)
            db.add(budget)
        if budget.reserved >= settings().brevo_daily_limit:
            raise SystemExit('Daily safety budget reached; no email sent.')
        budget.reserved += 1
        row = EmailDispatch(id=str(uuid4()), source_id=source, purpose='test', provider='brevo', state='sending')
        db.add(row)
        dispatch_id = row.id
    try:
        state, code, message_id, attempts = brevo_send(
            'havorabrahams@gmail.com',
            'AetherQore Workspace — email delivery test',
            'This is the single transactional-email test you authorized for AetherQore Workspace. No action or password is required. Please confirm whether this message arrived in your inbox or spam folder.',
            dispatch_id,
        )
    except Exception:
        state, code, message_id, attempts = 'uncertain', 'delivery_uncertain', None, 1
    with SessionLocal.begin() as db:
        lock_workspace(db)
        row = db.get(EmailDispatch, dispatch_id)
        row.state, row.failure_code, row.message_id, row.attempts, row.updated_at = state, code, message_id, attempts, now()
        status = db.get(EmailDeliveryStatus, 'email')
        if status is None:
            status = EmailDeliveryStatus(id='email')
            db.add(status)
        status.last_attempt_at = now()
        if state == 'accepted':
            status.last_accepted_at, status.failure_code = now(), None
        else:
            status.last_failure_at, status.failure_code = now(), code
    print('Test result: ' + state + ((' (' + code + ')') if code else '') + '. Inbox delivery requires recipient confirmation.')


if __name__ == '__main__':
    main()

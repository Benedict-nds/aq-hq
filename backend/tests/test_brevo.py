"""Synthetic HTTPS responses are not proof of Brevo activation or inbox delivery."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import time
import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select,func
from app import mail,members
from app.config import settings
from app.db import SessionLocal
from app.models import EmailToken,EmailDispatch,EmailSendBudget,EmailDeliveryStatus,Invitation

@pytest.fixture
def brevo(monkeypatch):
    s=settings()
    monkeypatch.setattr(s,'mail_provider','brevo')
    monkeypatch.setattr(s,'brevo_api_key',SecretStr('synthetic-secret-not-for-output'))
    monkeypatch.setattr(s,'mail_from','verified@example.test')
    monkeypatch.setattr(s,'brevo_daily_limit',250)
    calls=[];responses=[]
    class Client:
        def __init__(self,**kwargs):
            assert kwargs['trust_env'] is False and kwargs['follow_redirects'] is False
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kwargs):
            assert url=='https://api.brevo.com/v3/smtp/email'
            calls.append(kwargs)
            result=responses.pop(0)
            if isinstance(result,Exception):raise result
            return result
    monkeypatch.setattr(httpx,'Client',Client)
    return calls,responses


def response(status,body=None,headers=None):
    return httpx.Response(status,json=body or {},headers=headers or {},request=httpx.Request('POST','https://api.brevo.com/v3/smtp/email'))


def token():
    with SessionLocal.begin() as db:
        row=EmailToken(token_hash=members.digest('synthetic-reset-value-'+str(time())),purpose='reset',email='authorized@example.test',expires_at=int(time())+1800)
        db.add(row);db.flush();return row.id


def test_brevo_api_payload_acceptance_and_duplicate_job_guard(client,brevo,caplog):
    calls,responses=brevo;responses.append(response(201,{'messageId':'<synthetic-message>'}))
    source=token();link='http://localhost:5173/#reset=synthetic-private-capability'
    mail.deliver(source,'authorized@example.test',link,'reset')
    mail.deliver(source,'authorized@example.test',link,'reset')
    assert len(calls)==1
    data=calls[0]['json']
    assert data['to']==[{'email':'authorized@example.test'}] and data['sender']['email']=='verified@example.test'
    assert link in data['textContent']
    assert calls[0]['headers']['api-key']=='synthetic-secret-not-for-output'
    with SessionLocal() as db:
        dispatch=db.scalar(select(EmailDispatch))
        assert dispatch.state=='accepted' and dispatch.message_id=='<synthetic-message>' and dispatch.attempts==1
        assert data['headers']['idempotencyKey']==dispatch.id
        assert db.get(EmailSendBudget,__import__('app.models',fromlist=['now']).now().date().isoformat()).reserved==1
        assert db.get(EmailDeliveryStatus,'email').last_accepted_at
    assert 'synthetic-private-capability' not in caplog.text and 'synthetic-secret-not-for-output' not in caplog.text


@pytest.mark.parametrize('first',[httpx.ConnectTimeout('synthetic'),httpx.ConnectError('synthetic'),response(429,headers={'Retry-After':'0'})])
def test_only_explicit_non_acceptance_retries_same_key_and_payload(client,brevo,first):
    calls,responses=brevo;responses.extend([first,response(201,{'messageId':'<accepted-on-safe-retry>'})])
    mail.deliver(token(),'authorized@example.test','http://localhost:5173/#reset=private','reset')
    assert len(calls)==2 and calls[0]['json']==calls[1]['json']
    with SessionLocal() as db:assert db.scalar(select(EmailDispatch)).state=='accepted'


@pytest.mark.parametrize('result,code,state',[
    (httpx.ReadTimeout('private-provider-error'),'delivery_uncertain','uncertain'),
    (httpx.WriteTimeout('private-provider-error'),'delivery_uncertain','uncertain'),
    (response(503,{'message':'secret-echo'}),'delivery_uncertain','uncertain'),
    (response(400,{'code':'duplicate_parameter'}),'duplicate_unconfirmed','uncertain'),
    (response(201,{}),'delivery_uncertain','uncertain'),
    (response(401,{'message':'secret-echo'}),'authentication_failed','failed'),
    (response(403,{'message':'secret-echo'}),'permission_or_activation_required','failed'),
    (response(400,{'message':'secret-echo'}),'provider_rejected','failed'),
    (response(429,headers={'Retry-After':'60'}),'rate_limited','failed'),
])
def test_no_blind_retry_or_false_acceptance(client,brevo,result,code,state,caplog):
    calls,responses=brevo;responses.append(result)
    source=token();mail.deliver(source,'authorized@example.test','http://localhost:5173/#reset=private','reset')
    assert len(calls)==1
    with SessionLocal() as db:
        row=db.scalar(select(EmailDispatch));assert row.failure_code==code and row.state==state
        assert db.get(EmailDeliveryStatus,'email').last_accepted_at is None
        assert (db.get(EmailToken,source).used_at is None)==(state=='uncertain')
    assert 'secret-echo' not in caplog.text and 'private-provider-error' not in caplog.text


def test_free_budget_and_concurrent_delivery_claim(client,brevo,monkeypatch):
    calls,responses=brevo;responses.append(response(201,{'messageId':'<only-once>'}))
    monkeypatch.setattr(settings(),'brevo_daily_limit',1)
    source=token();gate=Barrier(2)
    def deliver(_):gate.wait();mail.deliver(source,'authorized@example.test','http://localhost:5173/#reset=private','reset')
    with ThreadPoolExecutor(max_workers=2) as executor:list(executor.map(deliver,range(2)))
    assert len(calls)==1
    next_source=token();mail.deliver(next_source,'authorized@example.test','http://localhost:5173/#reset=private','reset')
    assert len(calls)==1
    with SessionLocal() as db:
        denied=db.scalar(select(EmailDispatch).where(EmailDispatch.source_id==next_source))
        assert denied.state=='failed' and denied.failure_code=='daily_limit'


def test_invitation_email_idempotent_request_and_native_verification_flow(client,owner,brevo):
    calls,responses=brevo
    responses.extend([response(201,{'messageId':'<invitation>'}),response(201,{'messageId':'<verification>'}),response(201,{'messageId':'<recovery>'})])
    payload={'email':'authorized@example.test','role':'member','send_email':True,'request_key':'same-intent'}
    created=client.post('/api/invitations',headers=owner,json=payload)
    assert created.status_code==201,created.text
    again=client.post('/api/invitations',headers=owner,json=payload)
    assert again.status_code==201 and again.json()['id']==created.json()['id']
    assert again.json()['invitation_link'] is None and again.json()['reused']
    assert len(calls)==1
    assert client.post('/api/invitations',headers=owner,json={**payload,'role':'owner'}).status_code==409
    raw=created.json()['invitation_link'].split('=',1)[1]
    assert raw in calls[0]['json']['textContent']
    r=client.post('/api/auth/enrollment/request',json={'email':payload['email'],'invitation_token':raw})
    assert r.status_code==202,r.text
    verification=next(line for line in calls[1]['json']['textContent'].splitlines() if '/#enroll=' in line).split('=',1)[1]
    password='Personal verified password 2026!'
    assert client.post('/api/auth/password/set',json={'token':verification,'password':password,'password_confirmation':password}).status_code==200
    assert client.post('/api/auth/login',json={'email':payload['email'],'password':password}).status_code==200
    assert client.post('/api/auth/password/forgot',json={'email':payload['email']}).status_code==202
    reset=next(line for line in calls[2]['json']['textContent'].splitlines() if '/#reset=' in line).split('=',1)[1]
    changed='New personal verified password 2026!'
    assert client.post('/api/auth/password/set',json={'token':reset,'password':changed,'password_confirmation':changed}).status_code==200
    assert client.post('/api/auth/login',json={'email':payload['email'],'password':changed}).status_code==200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Invitation))==1
        assert db.scalar(select(func.count()).select_from(EmailDispatch))==3

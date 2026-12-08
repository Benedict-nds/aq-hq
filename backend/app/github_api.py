"""GitHub App integration; native AQ session for linking, OAuth identity verified by GitHub."""

import base64
import hashlib
import hmac
import json
from secrets import token_urlsafe
from time import time
from typing import Annotated, Literal
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, StringConstraints
from sqlalchemy import delete, select
from starlette.responses import RedirectResponse

from . import access, services
from . import github_client as gh
from . import github_service as svc
from .config import settings
from .db import get_db, lock_workspace
from .models import (
    GitHubCommand,
    GitHubDelivery,
    GitHubFlow,
    GitHubIdentity,
    GitHubNotice,
    GitHubRepository,
    GitHubTaskLink,
    OwnerSession,
)
from .schemas import Strict
from .security import actor, bearer, human, owner, throttle_action

router = APIRouter()
NumberId = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,19}$")]


@router.get("/api/github/settings")
def configuration(identity=Depends(human), db=Depends(get_db)):
    member = access.membership(db, identity)
    linked = db.get(GitHubIdentity, member.user_id)
    return {
        "configured": bool(gh.ready()),
        "owner": member.role == "owner",
        "identity": {
            "id": linked.github_id,
            "login": linked.login,
            "expires_at": linked.expires_at,
        }
        if linked
        else None,
        "callback_url": settings().public_app_url.rstrip("/")
        + "/api/github/oauth/callback",
        "webhook_url": settings().public_app_url.rstrip("/") + "/api/github/webhook",
    }


@router.post("/api/github/identity/start")
def start(
    request: Request,
    identity=Depends(human),
    credentials=Depends(bearer),
    db=Depends(get_db),
):
    if not gh.ready():
        raise HTTPException(503, "GitHub App configuration is incomplete")
    throttle_action(
        db,
        request.client.host if request.client else "unknown",
        "github-link",
        identity.user_id,
        20,
        5,
    )
    state, verifier = token_urlsafe(32), token_urlsafe(48)
    claims = jwt.decode(
        credentials.credentials,
        settings().jwt_secret,
        algorithms=["HS256"],
        audience="aq-workspace",
        issuer="aq-workspace",
    )
    db.add(
        GitHubFlow(
            id=hashlib.sha256(state.encode()).hexdigest(),
            user_id=identity.user_id,
            session_id=claims["jti"],
            verifier=gh.encrypt(verifier),
            expires_at=int(time()) + 600,
        )
    )
    db.commit()
    query = {
        "client_id": settings().github_client_id,
        "redirect_uri": settings().public_app_url.rstrip("/")
        + "/api/github/oauth/callback",
        "state": state,
        "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        )
        .decode()
        .rstrip("="),
        "code_challenge_method": "S256",
        "scope": "offline_access",
        "allow_signup": "false",
        "prompt": "select_account",
    }
    return {"url": "https://github.com/login/oauth/authorize?" + urlencode(query)}


@router.get("/api/github/oauth/callback")
def callback(
    code: str = Query(default="", max_length=1024),
    state: str = Query(default="", max_length=200),
    db=Depends(get_db),
):
    # No access log/query logging. Callback never auto-links an identity.
    lock_workspace(db)
    flow = db.get(GitHubFlow, hashlib.sha256(state.encode()).hexdigest())
    if (
        not gh.ready()
        or not flow
        or flow.used
        or flow.expires_at <= int(time())
        or flow.data
    ):
        raise HTTPException(
            410, "GitHub authorization expired or already used; start again"
        )
    session = db.get(OwnerSession, flow.session_id)
    if (
        not session
        or session.user_id != flow.user_id
        or session.expires_at <= int(time())
    ):
        raise HTTPException(401, "AQ session expired; sign in and start again")
    access.principal_for(db, flow.user_id)
    result = gh.call(
        "POST",
        "/login/oauth/access_token",
        "",
        {
            "client_id": settings().github_client_id,
            "client_secret": settings().github_client_secret.get_secret_value(),
            "code": code,
            "state": state,
            "code_verifier": gh.decrypt(flow.verifier),
            "redirect_uri": settings().public_app_url.rstrip("/")
            + "/api/github/oauth/callback",
        },
        oauth=True,
    )
    if (
        not result.get("access_token")
        or not 1 <= int(result.get("expires_in", 0)) <= 28800
    ):
        raise HTTPException(422, "An expiring GitHub App user token is required")
    user = gh.call("GET", "/user", result["access_token"])
    flow.data = {
        "github_id": str(user["id"]),
        "login": user["login"],
        "token": gh.encrypt(result["access_token"]),
        "expires_at": int(time()) + int(result["expires_in"]),
    }
    flow.verifier = ""
    db.commit()
    return RedirectResponse(
        settings().public_app_url.rstrip("/") + "/#settings", status_code=303
    )


@router.get("/api/github/identity/pending")
def pending(identity=Depends(human), credentials=Depends(bearer), db=Depends(get_db)):
    access.membership(db, identity)
    claims = jwt.decode(
        credentials.credentials,
        settings().jwt_secret,
        algorithms=["HS256"],
        audience="aq-workspace",
        issuer="aq-workspace",
    )
    rows = db.scalars(
        select(GitHubFlow).where(
            GitHubFlow.user_id == identity.user_id,
            GitHubFlow.used.is_(False),
            GitHubFlow.expires_at > int(time()),
            GitHubFlow.session_id == claims["jti"],
        )
    )
    return [
        {
            "id": r.id,
            "github_id": r.data["github_id"],
            "login": r.data["login"],
            "aq_user_id": r.user_id,
        }
        for r in rows
        if r.data
    ]


class Confirm(Strict):
    flow_id: str


@router.post("/api/github/identity/confirm")
def confirm(
    payload: Confirm,
    identity=Depends(human),
    credentials=Depends(bearer),
    db=Depends(get_db),
):
    lock_workspace(db)
    access.membership(db, identity)
    claims = jwt.decode(
        credentials.credentials,
        settings().jwt_secret,
        algorithms=["HS256"],
        audience="aq-workspace",
        issuer="aq-workspace",
    )
    flow = db.get(GitHubFlow, payload.flow_id)
    if (
        not flow
        or flow.user_id != identity.user_id
        or flow.session_id != claims["jti"]
        or flow.used
        or flow.expires_at <= int(time())
        or not flow.data
    ):
        raise HTTPException(
            410, "Verified GitHub identity review expired or unavailable"
        )
    existing = db.scalar(
        select(GitHubIdentity).where(GitHubIdentity.github_id == flow.data["github_id"])
    )
    if existing and existing.user_id != identity.user_id:
        raise HTTPException(
            409, "GitHub identity already belongs to another AQ account"
        )
    own = db.get(GitHubIdentity, identity.user_id)
    if own and own.github_id != flow.data["github_id"]:
        raise HTTPException(
            409,
            "Disconnect your previous GitHub identity before linking a different one",
        )
    if not own:
        own = GitHubIdentity(user_id=identity.user_id, **flow.data)
        db.add(own)
    else:
        own.login = flow.data["login"]
        own.token = flow.data["token"]
        own.expires_at = flow.data["expires_at"]
    flow.used = True
    flow.data = {}
    services.audit(
        db,
        identity,
        "github.identity_linked",
        identity.user_id,
        {"github_id": own.github_id},
    )
    db.commit()
    return {"github_id": own.github_id, "login": own.login}


@router.delete("/api/github/identity")
def disconnect(identity=Depends(human), db=Depends(get_db)):
    lock_workspace(db)
    access.membership(db, identity)
    db.execute(delete(GitHubIdentity).where(GitHubIdentity.user_id == identity.user_id))
    db.execute(delete(GitHubFlow).where(GitHubFlow.user_id == identity.user_id))
    services.audit(db, identity, "github.identity_disconnected", identity.user_id, {})
    db.commit()
    return {"disconnected": True}


@router.get("/api/github/installations")
def installations(identity=Depends(owner), db=Depends(get_db)):
    token = svc.user_token(db, identity)
    rows = gh.call("GET", "/user/installations?per_page=100", token).get(
        "installations", []
    )
    return [
        {
            "id": str(i["id"]),
            "account": i["account"]["login"],
            "repository_selection": i["repository_selection"],
        }
        for i in rows
        if str(i["app_id"]) == settings().github_app_id
    ]


@router.get("/api/github/installations/{installation_id}/repositories")
def available(installation_id: NumberId, identity=Depends(owner), db=Depends(get_db)):
    rows = gh.pages(
        f"/user/installations/{installation_id}/repositories",
        svc.user_token(db, identity),
    )
    return [{"id": str(r["id"]), "full_name": r["full_name"]} for r in rows]


class RepoInput(Strict):
    installation_id: NumberId
    repository_id: NumberId


@router.post("/api/github/projects/{project_id}/repositories", status_code=201)
def link_repo(
    project_id: str, payload: RepoInput, identity=Depends(owner), db=Depends(get_db)
):
    lock_workspace(db)
    access.require_owner(db, identity)
    access.read(db, "projects", project_id, identity)
    token = svc.user_token(db, identity)
    installs = gh.call("GET", "/user/installations?per_page=100", token).get(
        "installations", []
    )
    if not any(
        str(i["id"]) == payload.installation_id
        and str(i["app_id"]) == settings().github_app_id
        and i.get("repository_selection") == "selected"
        for i in installs
    ):
        raise HTTPException(
            403, "Use this GitHub App installed on selected repositories only"
        )
    selected = next(
        (
            r
            for r in gh.pages(
                f"/user/installations/{payload.installation_id}/repositories", token
            )
            if str(r["id"]) == payload.repository_id
        ),
        None,
    )
    if not selected:
        raise HTTPException(
            403, "Repository is not selected for this installation and user"
        )
    # GitHub-issued installation token verifies this is our App's installation.
    app_token = gh.installation_token(payload.installation_id, payload.repository_id)
    actual = gh.call("GET", f"/repositories/{payload.repository_id}", app_token)
    if str(actual["id"]) != payload.repository_id:
        raise HTTPException(403, "Repository mismatch")
    repo = db.scalar(
        select(GitHubRepository).where(
            GitHubRepository.project_id == project_id,
            GitHubRepository.repository_id == payload.repository_id,
        )
    )
    if repo:
        repo.installation_id = payload.installation_id
        repo.full_name = actual["full_name"]
        repo.active = True
        repo.version += 1
        repo.dirty_version += 1
        repo.sync_due = int(time())
    else:
        repo = GitHubRepository(
            project_id=project_id,
            installation_id=payload.installation_id,
            repository_id=payload.repository_id,
            full_name=actual["full_name"],
            sync_due=int(time()),
        )
        db.add(repo)
    db.flush()
    services.audit(
        db,
        identity,
        "github.repository_linked",
        repo.id,
        {"project_id": project_id, "repository_id": repo.repository_id},
    )
    db.commit()
    return svc.public_repo(repo)


@router.get("/api/github/projects/{project_id}")
def project(project_id: str, identity=Depends(actor), db=Depends(get_db)):
    return svc.list_repositories(db, project_id, identity)


@router.post("/api/github/repositories/{link_id}/refresh", status_code=202)
def refresh(link_id: str, identity=Depends(human), db=Depends(get_db)):
    lock_workspace(db)
    repo, _ = svc.repository(db, link_id, identity)
    repo.dirty_version += 1
    repo.sync_due = (
        max(int(time()), repo.sync_due) if repo.error == "rate_limited" else int(time())
    )
    db.commit()
    return {"queued": True, "retry_at": repo.sync_due}


@router.delete("/api/github/repositories/{link_id}")
def unlink(link_id: str, identity=Depends(owner), db=Depends(get_db)):
    lock_workspace(db)
    access.require_owner(db, identity)
    repo = db.get(GitHubRepository, link_id)
    if not repo:
        raise HTTPException(404, "Repository link not found")
    access.read(db, "projects", repo.project_id, identity)
    repo.active = False
    repo.version += 1
    services.audit(db, identity, "github.repository_unlinked", repo.id, {})
    db.commit()
    return {"unlinked": True}


@router.get("/api/github/repositories/{link_id}/assignees")
def assignees(link_id: str, identity=Depends(human), db=Depends(get_db)):
    repo, token = svc.repository(db, link_id, identity, True)
    return [
        {"id": str(x["id"]), "login": x["login"]}
        for x in gh.pages(f"/repos/{repo.full_name}/assignees", token)
    ]


@router.get("/api/github/repositories/{link_id}/pulls/{number}")
def pull(link_id: str, number: int, identity=Depends(actor), db=Depends(get_db)):
    if number < 1:
        raise HTTPException(422, "Invalid PR number")
    repo, token = svc.repository(db, link_id, identity)
    return svc.pull_details(repo, number, token)


class TaskLinkInput(Strict):
    repository_link_id: str
    kind: Literal["issue", "pr"]
    number: int = Field(ge=1)
    expected_task_version: int = Field(ge=1)


@router.get("/api/github/tasks/{task_id}")
def task_links(task_id: str, identity=Depends(actor), db=Depends(get_db)):
    access.read(db, "tasks", task_id, identity)
    out = []
    for link in db.scalars(
        select(GitHubTaskLink).where(GitHubTaskLink.task_id == task_id)
    ):
        try:
            repo, _ = svc.repository(db, link.repository_link_id, identity)
        except HTTPException:
            continue
        out.append(
            {
                "id": link.id,
                "repository_link_id": repo.id,
                "full_name": repo.full_name,
                "kind": link.kind,
                "number": link.number,
                "url": f"https://github.com/{repo.full_name}/"
                + ("pull" if link.kind == "pr" else "issues")
                + f"/{link.number}",
            }
        )
    return out


@router.post("/api/github/tasks/{task_id}/links", status_code=201)
def task_link(
    task_id: str, payload: TaskLinkInput, identity=Depends(human), db=Depends(get_db)
):
    result = svc.link_task(db, {**payload.model_dump(), "task_id": task_id}, identity)
    db.commit()
    return result


class TaskUnlinkInput(Strict):
    expected_task_version: int = Field(ge=1)


@router.post("/api/github/tasks/{task_id}/links/{link_id}/remove")
def remove_task_link(task_id: str, link_id: str, payload: TaskUnlinkInput, identity=Depends(human), db=Depends(get_db)):
    result = svc.unlink_task(db, task_id, link_id, payload.expected_task_version, identity)
    db.commit()
    return result


@router.post("/api/github/issues", status_code=202)
def create_issue(payload: svc.IssueInput, identity=Depends(human), db=Depends(get_db)):
    result = svc.enqueue(db, payload.model_dump(mode="json"), identity)
    db.commit()
    return result


@router.get("/api/github/commands/{command_id}")
def command(command_id: str, identity=Depends(actor), db=Depends(get_db)):
    row = db.get(GitHubCommand, command_id)
    if not row:
        raise HTTPException(404, "Command not found")
    svc.repository(db, row.repository_link_id, identity)
    if (
        access.membership(db, identity).role != "owner"
        and identity.user_id != row.user_id
    ):
        raise HTTPException(404, "Command not found")
    return svc.command_public(row)


@router.get("/api/github/notifications")
def notifications(identity=Depends(human), db=Depends(get_db)):
    member = access.membership(db, identity)
    out = []
    authorized = {}
    for row in db.scalars(
        select(GitHubNotice)
        .where(GitHubNotice.user_id == member.user_id)
        .order_by(GitHubNotice.created_at.desc())
        .limit(100)
    ):
        if row.repository_link_id not in authorized:
            try:
                authorized[row.repository_link_id] = svc.repository(
                    db, row.repository_link_id, identity
                )[0]
            except (HTTPException, gh.ProviderError):
                authorized[row.repository_link_id] = None
        repo = authorized[row.repository_link_id]
        if repo:
            out.append(
                {
                    "id": row.id,
                    "read": row.read_at is not None,
                    "kind": row.kind,
                    "title": row.title,
                    "number": row.number,
                    "project_id": repo.project_id,
                    "repository": repo.full_name,
                }
            )
    return out


@router.post("/api/github/notifications/{notice_id}/read")
def mark_read(notice_id: str, identity=Depends(human), db=Depends(get_db)):
    row = db.get(GitHubNotice, notice_id)
    if not row or row.user_id != identity.user_id:
        raise HTTPException(404, "Notification not found")
    svc.repository(db, row.repository_link_id, identity)
    from .models import now

    row.read_at = now()
    db.commit()
    return {"read": True}


@router.post("/api/github/webhook", status_code=202)
async def webhook(request: Request, db=Depends(get_db)):
    if not gh.ready():
        raise HTTPException(503, "GitHub App is not configured")
    raw = await request.body()
    expected = (
        "sha256="
        + hmac.new(
            settings().github_webhook_secret.get_secret_value().encode(),
            raw,
            hashlib.sha256,
        ).hexdigest()
    )
    if not hmac.compare_digest(
        request.headers.get("x-hub-signature-256", "").encode(), expected.encode()
    ):
        raise HTTPException(401, "Invalid GitHub webhook signature")
    delivery = request.headers.get("x-github-delivery", "")
    event = request.headers.get("x-github-event", "")
    if (
        not delivery
        or len(delivery) > 100
        or event
        not in (
            "ping",
            "installation",
            "installation_repositories",
            "github_app_authorization",
            "issues",
            "pull_request",
            "pull_request_review",
            "workflow_run",
            "check_run",
            "check_suite",
            "status",
        )
    ):
        raise HTTPException(422, "Unsupported webhook or missing delivery ID")
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "Invalid webhook JSON") from None
    if (
        not isinstance(data, dict)
        or any(
            not isinstance(data.get(k, {}), dict)
            for k in ("installation", "repository", "sender")
        )
        or not isinstance(data.get("repositories_removed", []), list)
    ):
        raise HTTPException(422, "Invalid webhook shape")
    lock_workspace(db)
    if db.get(GitHubDelivery, delivery):
        return {"duplicate": True}
    db.add(GitHubDelivery(id=delivery, event=event))
    if event == "github_app_authorization" and data.get("action") == "revoked":
        db.execute(
            delete(GitHubIdentity).where(
                GitHubIdentity.github_id == str(data.get("sender", {}).get("id"))
            )
        )
    installation = str(data.get("installation", {}).get("id", ""))
    for repo in db.scalars(
        select(GitHubRepository).where(GitHubRepository.installation_id == installation)
    ):
        if (
            data.get("repository")
            and str(data["repository"]["id"]) != repo.repository_id
        ):
            continue
        removed = {
            str(r.get("id"))
            for r in data.get("repositories_removed", [])
            if isinstance(r, dict)
        }
        if (
            data.get("action") in ("deleted", "suspend")
            and event == "installation"
            or repo.repository_id in removed
        ):
            repo.active = False
            repo.version += 1
        else:
            repo.sync_due = int(time())
            repo.dirty_version += 1
    db.commit()
    return {"accepted": True}

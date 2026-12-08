"""Project- and GitHub-authorized reads, durable commands and canonical synchronization."""

from datetime import UTC
from hashlib import sha256
from time import time
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select

from . import access, services
from . import github_client as gh
from .db import lock_workspace
from .models import (
    GitHubCommand,
    GitHubIdentity,
    GitHubNotice,
    GitHubRepository,
    GitHubTaskLink,
    now,
)
from .schemas import Note, Short, Strict


class IssueInput(Strict):
    repository_link_id: str
    task_id: str
    expected_task_version: int = Field(ge=1)
    expected_repository_version: int = Field(ge=1)
    title: Short
    body: Note = ""
    assignees: list[str] = Field(default_factory=list, max_length=10)
    request_key: str = Field(min_length=1, max_length=100)


def user_token(db, identity):
    member = access.membership(db, identity)
    linked = db.get(GitHubIdentity, member.user_id)
    if not gh.ready() or not linked or linked.expires_at <= int(time()):
        raise HTTPException(403, "Link or renew your GitHub identity in Settings first")
    return gh.decrypt(linked.token)


def repository(db, link_id, identity, write=False):
    member = access.membership(db, identity)
    repo = db.get(GitHubRepository, link_id)
    if not repo or not repo.active:
        raise HTTPException(404, "Repository link not found")
    access.read(db, "projects", repo.project_id, identity)
    if write and member.role == "viewer":
        raise HTTPException(403, "Viewers cannot change GitHub records")
    token = user_token(db, identity)
    # User-to-server tokens intersect the GitHub user's rights with selected App repositories.
    remote = gh.call("GET", f"/repos/{repo.full_name}", token)
    if str(remote.get("id")) != repo.repository_id:
        raise HTTPException(
            403, "Repository identity changed; owner relinking required"
        )
    available = gh.pages(
        f"/user/installations/{repo.installation_id}/repositories", token
    )
    if not any(str(r["id"]) == repo.repository_id for r in available):
        raise HTTPException(
            403, "Repository is not selected for this GitHub installation and user"
        )
    if write and not any(
        remote.get("permissions", {}).get(k)
        for k in ("push", "triage", "maintain", "admin")
    ):
        raise HTTPException(403, "GitHub issue writes require triage or write access")
    return repo, token


def public_repo(repo):
    return {
        "id": repo.id,
        "project_id": repo.project_id,
        "full_name": repo.full_name,
        "version": repo.version,
        "installation_id": repo.installation_id,
        "repository_id": repo.repository_id,
        "active": repo.active,
        "synced_at": repo.synced_at.isoformat() if repo.synced_at else None,
        "error": repo.error,
        "data": repo.cache,
    }


def list_repositories(db, project_id, identity):
    access.read(db, "projects", project_id, identity)
    result = []
    for repo in db.scalars(
        select(GitHubRepository).where(
            GitHubRepository.project_id == project_id, GitHubRepository.active.is_(True)
        )
    ):
        try:
            repository(db, repo.id, identity)
        except HTTPException:
            continue
        except gh.ProviderError as error:
            if error.category == "access_denied":
                continue
            raise
        result.append(public_repo(repo))
    return result


def validate_issue(db, data, identity):
    payload = IssueInput.model_validate(data)
    repo, token = repository(db, payload.repository_link_id, identity, True)
    task = access.read(db, "tasks", payload.task_id, identity)
    if task.data["project_id"] != repo.project_id:
        raise HTTPException(
            422, "Task and repository must belong to the same AQ project"
        )
    if (
        task.version != payload.expected_task_version
        or repo.version != payload.expected_repository_version
    ):
        raise HTTPException(409, "Task or repository link changed; refresh and review")
    eligible = {
        item["login"] for item in gh.pages(f"/repos/{repo.full_name}/assignees", token)
    }
    if any(login not in eligible for login in payload.assignees):
        raise HTTPException(
            422, "Choose eligible GitHub assignees from this repository"
        )
    return payload, repo


def enqueue(db, data, identity):
    lock_workspace(db)
    payload = IssueInput.model_validate(data)
    member = access.membership(db, identity)
    key = sha256((member.user_id + ":" + payload.request_key).encode()).hexdigest()
    existing = db.scalar(select(GitHubCommand).where(GitHubCommand.request_key == key))
    if existing:
        repository(db, existing.repository_link_id, identity)
        if existing.payload != payload.model_dump(mode="json"):
            raise HTTPException(
                409, "Request key already used for another GitHub issue"
            )
        return command_public(existing)
    payload, repo = validate_issue(db, data, identity)
    command = GitHubCommand(
        request_key=key,
        user_id=member.user_id,
        agent_identity=getattr(identity, "identity_id", None)
        if access.is_agent(identity)
        else None,
        repository_link_id=repo.id,
        task_id=payload.task_id,
        payload=payload.model_dump(mode="json"),
    )
    # Explicit sentinel preserves legacy agent authority on background execution.
    if access.is_agent(identity) and not command.agent_identity:
        command.agent_identity = "legacy-local-agent"
    db.add(command)
    db.flush()
    services.audit(
        db,
        identity,
        "github.issue_queued",
        command.id,
        {"repository_link_id": repo.id, "task_id": payload.task_id},
    )
    return command_public(command)


def command_public(command):
    return {
        "id": command.id,
        "kind": "github_issue",
        "state": command.state,
        "result": command.result,
        "repository_link_id": command.repository_link_id,
        "task_id": command.task_id,
    }


def issue_summary(item):
    return {
        k: item.get(k) for k in ("number", "title", "state", "updated_at", "html_url")
    }


def pull_details(repo, number, token):
    p = gh.call("GET", f"/repos/{repo.full_name}/pulls/{number}", token)
    reviews = gh.pages(f"/repos/{repo.full_name}/pulls/{number}/reviews", token)
    latest = {}
    for review in sorted(reviews, key=lambda x: x.get("submitted_at") or ""):
        if review.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[str(review["user"]["id"])] = review
    states = [r["state"] for r in latest.values()]
    head = p["head"]["sha"]
    checks = gh.call(
        "GET", f"/repos/{repo.full_name}/commits/{head}/check-runs?per_page=100", token
    )
    statuses = gh.call(
        "GET", f"/repos/{repo.full_name}/commits/{head}/status?per_page=100", token
    )
    return {
        **issue_summary(p),
        "kind": "pr",
        "merged": bool(p.get("merged")),
        "mergeable": p.get("mergeable"),
        "merge_status": p.get("mergeable_state") or "unknown",
        "head_sha": head,
        "requested_reviewers": [
            {"id": str(x["id"]), "login": x["login"]}
            for x in p.get("requested_reviewers", [])
        ],
        "requested_teams": [x.get("name") for x in p.get("requested_teams", [])],
        "author_id": str(p["user"]["id"]),
        "review_status": "changes_requested"
        if "CHANGES_REQUESTED" in states
        else "approved"
        if "APPROVED" in states
        else "pending",
        "checks": [
            {
                "name": c["name"],
                "status": c["status"],
                "conclusion": c.get("conclusion"),
            }
            for c in checks.get("check_runs", [])
        ],
        "commit_status": statuses.get("state", "unknown"),
    }


def notify(db, repo, kind, title, number, revision, github_ids=None):
    for linked in db.scalars(select(GitHubIdentity)):
        if github_ids is not None and linked.github_id not in github_ids:
            continue
        try:
            who = access.principal_for(db, linked.user_id)
            access.read(db, "projects", repo.project_id, who)
        except HTTPException:
            continue
        key = sha256(
            f"{repo.id}:{linked.user_id}:{kind}:{number}:{revision}".encode()
        ).hexdigest()
        if not db.get(GitHubNotice, key):
            db.add(
                GitHubNotice(
                    id=key,
                    user_id=linked.user_id,
                    repository_link_id=repo.id,
                    kind=kind,
                    title=title[:300],
                    number=number,
                )
            )


def sync_repo(db, repo):
    started = now()
    generation = repo.dirty_version
    token = gh.installation_token(repo.installation_id, repo.repository_id)
    remote = gh.call("GET", f"/repos/{repo.full_name}", token)
    if str(remote.get("id")) != repo.repository_id:
        raise gh.ProviderError("repository_identity_changed")
    pulls = gh.pages(
        f"/repos/{repo.full_name}/pulls?state=open&sort=updated&direction=desc", token
    )
    recent_closed = gh.call(
        "GET",
        f"/repos/{repo.full_name}/pulls?state=closed&sort=updated&direction=desc&per_page=20",
        token,
    )
    # Bounded enrichment; all open PR names/review requests are still shown.
    enriched = []
    for p in (pulls + recent_closed)[:20]:
        enriched.append(pull_details(repo, int(p["number"]), token))
    known = {p["number"] for p in enriched}
    for p in pulls:
        if p["number"] not in known:
            enriched.append(
                {
                    **issue_summary(p),
                    "kind": "pr",
                    "requested_reviewers": [
                        {"id": str(x["id"]), "login": x["login"]}
                        for x in p.get("requested_reviewers", [])
                    ],
                    "review_status": "not_loaded",
                    "merge_status": "not_loaded",
                    "merged": False,
                }
            )
    issues = gh.call(
        "GET",
        f"/repos/{repo.full_name}/issues?state=all&sort=updated&direction=desc&per_page=100",
        token,
    )
    runs = gh.call(
        "GET", f"/repos/{repo.full_name}/actions/runs?per_page=30", token
    ).get("workflow_runs", [])
    data = {
        "pulls": enriched,
        "issues": [issue_summary(x) for x in issues if "pull_request" not in x],
        "workflows": [
            {
                k: x.get(k)
                for k in (
                    "id",
                    "name",
                    "status",
                    "conclusion",
                    "head_sha",
                    "run_attempt",
                    "html_url",
                    "updated_at",
                )
            }
            for x in runs
        ],
        "limits": "Recent 100 issues, 30 workflow runs, and 20 enriched PRs. All open PRs are listed; load individual PR details for older reviews/checks.",
    }
    # Webhooks only mark dirty; canonical API snapshots cannot regress from an old payload.
    lock_workspace(db)
    db.refresh(repo, ["dirty_version", "active", "sync_due", "synced_at"])
    if not repo.active:
        return

    if repo.synced_at and repo.synced_at.replace(tzinfo=UTC) > started:
        repo.sync_due = int(time())
        return
    repo.cache = data
    repo.synced_at = now()
    repo.sync_due = 0 if repo.dirty_version == generation else int(time())
    repo.error = None
    for p in enriched:
        rev = p.get("updated_at") or ""
        if p.get("requested_reviewers"):
            notify(
                db,
                repo,
                "review_requested",
                p["title"],
                p["number"],
                rev,
                {x["id"] for x in p["requested_reviewers"]},
            )
        if p.get("review_status") == "changes_requested":
            notify(
                db,
                repo,
                "changes_requested",
                p["title"],
                p["number"],
                rev,
                {p["author_id"]},
            )
        if p.get("merged"):
            notify(db, repo, "pull_merged", p["title"], p["number"], rev)
    for run in data["workflows"]:
        if run["conclusion"] in ("failure", "timed_out", "action_required"):
            notify(
                db,
                repo,
                "workflow_failed",
                run["name"] or "Workflow failed",
                None,
                str(run["id"]) + ":" + str(run["run_attempt"]),
            )
    services.audit(
        db,
        "github-app",
        "github.synchronized",
        repo.id,
        {"repository_link_id": repo.id},
    )


def execute_command(db, command):
    identity = access.principal_for(
        db, command.user_id, bool(command.agent_identity), command.agent_identity
    )
    payload, repo = validate_issue(db, command.payload, identity)
    token = gh.installation_token(repo.installation_id, repo.repository_id)
    # A persistent pre-send claim is committed BEFORE any issue POST. Unknown
    # outcomes can only reconcile using this marker, never automatically resend.
    command.state = "sending"
    command.retry_at = int(time()) + 120
    db.commit()
    lock_workspace(db)
    payload, repo = validate_issue(db, command.payload, identity)
    marker = f"<!-- aq-command:{command.id} -->"
    try:
        item = gh.call(
            "POST",
            f"/repos/{repo.full_name}/issues",
            token,
            {
                "title": payload.title,
                "body": payload.body + "\n\n" + marker,
                "assignees": payload.assignees,
            },
        )
    except gh.ProviderError as error:
        command.state = (
            "queued"
            if error.category == "rate_limited"
            else "uncertain"
            if "uncertain" in error.category
            else "failed"
        )
        command.retry_at = int(time()) + error.retry_after
        command.result = {"error": error.category}
        db.commit()
        return
    finish_command(db, command, repo, item)


def finish_command(db, command, repo, item):
    if not isinstance(item.get("number"), int):
        command.state = "uncertain"
        command.result = {"error": "response_uncertain"}
        db.commit()
        return
    command.state = "succeeded"
    command.result = issue_summary(item)
    existing = db.scalar(
        select(GitHubTaskLink).where(
            GitHubTaskLink.task_id == command.task_id,
            GitHubTaskLink.repository_link_id == repo.id,
            GitHubTaskLink.kind == "issue",
            GitHubTaskLink.number == item["number"],
        )
    )
    if not existing:
        db.add(
            GitHubTaskLink(
                task_id=command.task_id,
                repository_link_id=repo.id,
                kind="issue",
                number=item["number"],
            )
        )
    repo.sync_due = int(time())
    services.audit(
        db,
        "github-app",
        "github.issue_created",
        command.id,
        {
            "number": item["number"],
            "repository_link_id": repo.id,
            "initiating_user_id": command.user_id,
        },
    )
    db.commit()


def process_once():
    from .db import SessionLocal

    if not gh.ready():
        return
    with SessionLocal() as db:
        lock_workspace(db)
        cmd = db.scalar(
            select(GitHubCommand)
            .where(
                GitHubCommand.state == "queued", GitHubCommand.retry_at <= int(time())
            )
            .order_by(GitHubCommand.created_at)
        )
        if cmd:
            try:
                execute_command(db, cmd)
            except (HTTPException, gh.ProviderError) as error:
                cmd.state = (
                    "queued"
                    if isinstance(error, gh.ProviderError)
                    and error.category == "rate_limited"
                    else "failed"
                )
                cmd.retry_at = int(time()) + getattr(error, "retry_after", 60)
                cmd.result = {
                    "error": error.category
                    if isinstance(error, gh.ProviderError)
                    else "authorization_or_version_changed"
                }
                db.commit()
            return
        # An interrupted send is NEVER replayed. Reconcile by a durable marker.
        cmd = db.scalar(
            select(GitHubCommand).where(
                GitHubCommand.state.in_(["sending", "uncertain"]),
                GitHubCommand.retry_at <= int(time()),
            )
        )
        if cmd:
            cmd.state = "uncertain"
            cmd.retry_at = int(time()) + 300
            db.commit()
            try:
                identity = access.principal_for(
                    db, cmd.user_id, bool(cmd.agent_identity), cmd.agent_identity
                )
                repo, _ = repository(db, cmd.repository_link_id, identity, True)
                token = gh.installation_token(repo.installation_id, repo.repository_id)
                marker = f"<!-- aq-command:{cmd.id} -->"
                matches = [
                    x
                    for x in gh.pages(
                        f"/repos/{repo.full_name}/issues?state=all&sort=created&direction=desc",
                        token,
                    )
                    if marker in (x.get("body") or "")
                ]
                if len(matches) == 1:
                    finish_command(db, cmd, repo, matches[0])
            except (HTTPException, gh.ProviderError):
                db.rollback()
            return
        repo = db.scalar(
            select(GitHubRepository).where(
                GitHubRepository.active.is_(True),
                GitHubRepository.sync_due > 0,
                GitHubRepository.sync_due <= int(time()),
            )
        )
        if repo:
            repo.sync_due = int(time()) + 600
            db.commit()
            try:
                sync_repo(db, repo)
            except gh.ProviderError as error:
                repo.error = error.category
                repo.sync_due = int(time()) + error.retry_after
            db.commit()


class TaskLinkInput(Strict):
    task_id: str
    repository_link_id: str
    kind: Literal["issue", "pr"]
    number: int = Field(ge=1)
    expected_task_version: int = Field(ge=1)


def validate_link(db, data, identity):
    payload = TaskLinkInput.model_validate(data)
    repo, token = repository(db, payload.repository_link_id, identity, True)
    task = access.read(db, "tasks", payload.task_id, identity)
    if task.data["project_id"] != repo.project_id:
        raise HTTPException(422, "Task and repository must belong to the same project")
    if task.version != payload.expected_task_version:
        raise HTTPException(409, "Task changed; refresh")
    target = gh.call(
        "GET",
        f"/repos/{repo.full_name}/{'pulls' if payload.kind == 'pr' else 'issues'}/{payload.number}",
        token,
    )
    if payload.kind == "issue" and "pull_request" in target:
        raise HTTPException(422, "This number is a pull request")
    return payload, repo


def link_task(db, data, identity):
    lock_workspace(db)
    payload, repo = validate_link(db, data, identity)
    row = db.scalar(
        select(GitHubTaskLink).where(
            GitHubTaskLink.task_id == payload.task_id,
            GitHubTaskLink.repository_link_id == repo.id,
            GitHubTaskLink.kind == payload.kind,
            GitHubTaskLink.number == payload.number,
        )
    )
    if not row:
        row = GitHubTaskLink(
            task_id=payload.task_id,
            repository_link_id=repo.id,
            kind=payload.kind,
            number=payload.number,
        )
        db.add(row)
        db.flush()
        services.audit(
            db,
            identity,
            "github.task_linked",
            payload.task_id,
            {
                "kind": payload.kind,
                "number": payload.number,
                "repository_link_id": repo.id,
            },
        )
    return {"id": row.id, "kind": "github_link"}


def unlink_task(db, task_id, link_id, expected_task_version, identity):
    """Remove only AQ's association. Never call a GitHub write endpoint."""
    lock_workspace(db)
    if access.is_agent(identity):
        raise HTTPException(403, "Agents cannot remove task links directly")
    task = access.read(db, "tasks", task_id, identity)
    link = db.get(GitHubTaskLink, link_id)
    if not link or link.task_id != task.id:
        raise HTTPException(404, "Task link not found")
    repo, _ = repository(db, link.repository_link_id, identity, True)
    if repo.project_id != task.data["project_id"]:
        raise HTTPException(422, "Task and repository must belong to the same project")
    if task.version != expected_task_version:
        raise HTTPException(409, "Task changed; refresh before removing this link")
    detail = {"link_id": link.id, "repository_link_id": repo.id, "kind": link.kind, "number": link.number}
    db.delete(link)
    services.audit(db, identity, "github.task_unlinked", task.id, detail, principal=identity)
    db.flush()
    return {"id": link_id, "removed": True}

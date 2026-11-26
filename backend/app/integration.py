"""Conservative, durable evidence for the configured OAuth integration.

No token, credential or provider configuration is returned to the browser.
A completed workflow proves a versioned approved read-back, never availability.
"""

from hashlib import sha256
import json
import logging
from datetime import timezone
from sqlalchemy.exc import SQLAlchemyError
from .db import SessionLocal, lock_workspace
from .models import IntegrationEvidence, Proposal, now

log = logging.getLogger("aq.http")


def binding_id(config, user_id=None, identity_id=None):
    fields = (
        "resource_url",
        "oauth_issuer",
        "oauth_jwks_url",
        "oauth_subject",
        "oauth_client_id",
        "oauth_owner_id",
        "oauth_tunnel_id",
    )
    binding = {k: getattr(config, k) for k in fields}
    if user_id:
        binding.pop("oauth_subject", None)
        binding.pop("oauth_owner_id", None)
        binding.update(user_id=user_id, identity_id=identity_id)
    return sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()


def timestamp(value):
    if value is None:
        return None
    return (
        value.replace(tzinfo=value.tzinfo or timezone.utc)
        .astimezone(timezone.utc)
        .isoformat()
    )


def observe(binding, method=None, path=None, result=None):
    """Called only from the OAuth-authorized MCP boundary, never REST or stdio.

    Retain bounded read/proposal correlations. The approved saved result must
    exactly match the subsequent MCP read before verification is recorded.
    """
    try:
        with SessionLocal.begin() as db:
            lock_workspace(db)
            state = db.get(IntegrationEvidence, binding)
            if state is None:
                state = IntegrationEvidence(id=binding, data={})
                db.add(state)
            if method is None:
                state.last_authenticated_at = now()
                return
            reads = dict(state.data.get("reads", {}))
            attempts = dict(state.data.get("attempts", {}))
            if method == "GET" and record_read(path) and isinstance(result, dict):
                record_id, version = result["id"], result["version"]
                for proposal_id, attempt in list(attempts.items()):
                    if attempt["record_id"] != record_id:
                        continue
                    proposal = db.get(Proposal, proposal_id)
                    if proposal and proposal.status == "approved" and proposal.result:
                        saved = proposal.result[0]
                        if (
                            len(proposal.operations) == 1
                            and all(
                                saved.get(k) == result.get(k)
                                for k in ("id", "kind", "version", "data")
                            )
                            and version == attempt["expected_version"] + 1
                        ):
                            state.last_verified_at = now()
                            del attempts[proposal_id]
                # A read after proposal submission cannot retroactively be its first read.
                reads.pop(record_id, None)
                reads[record_id] = version
            elif (
                method == "POST"
                and path == "/api/proposals"
                and isinstance(result, dict)
                and result.get("status") == "pending"
            ):
                proposal_id = result["id"]
                proposal = db.get(Proposal, proposal_id)
                if proposal and len(proposal.operations) == 1:
                    op = proposal.operations[0]
                    if (
                        op["kind"] in ("projects", "tasks")
                        and op["action"] == "update"
                        and reads.get(op["record_id"]) == op["expected_version"]
                    ):
                        # Only a proposal CREATED after the integration's read may qualify.
                        # A timestamp accompanies the read in the evidence below.
                        read_at = state.data.get("read_at", {}).get(op["record_id"])
                        created_at = timestamp(proposal.created_at)
                        if read_at and read_at <= created_at:
                            attempts[proposal_id] = {
                                "record_id": op["record_id"],
                                "expected_version": op["expected_version"],
                            }
            read_times = dict(state.data.get("read_at", {}))
            if method == "GET" and record_read(path) and isinstance(result, dict):
                read_times[result["id"]] = timestamp(now())
            reads = dict(list(reads.items())[-32:])
            state.data = {
                "reads": reads,
                "read_at": {k: read_times[k] for k in reads if k in read_times},
                "attempts": dict(list(attempts.items())[-32:]),
            }
    except SQLAlchemyError:
        # Evidence loss must never apply a proposal or turn telemetry into a write
        # authority. Return no invented status if a telemetry write is unavailable.
        log.warning(json.dumps({"event": "integration_evidence_unavailable"}))


def record_read(path):
    parts = path.strip("/").split("/")
    return (
        len(parts) == 4
        and parts[:2] == ["api", "records"]
        and parts[2] in ("projects", "tasks")
    )


def workspace_settings(db, identity):
    from .config import settings
    from .mcp.http import HttpSettings, oauth_parameters
    from .models import OAuthIdentity, Workspace
    from . import access
    from sqlalchemy import select

    config = settings()
    member = access.membership(db, identity)
    ready, endpoint = False, None
    links = []
    authenticated_at, verified_at = None, None
    try:
        oauth = HttpSettings()
        _, endpoint = oauth_parameters(oauth, config)
        ready = True
        links = list(
            db.scalars(
                select(OAuthIdentity).where(
                    OAuthIdentity.user_id == member.user_id,
                    OAuthIdentity.issuer == oauth.oauth_issuer,
                )
            )
        )
        # Personal history can span multiple explicitly linked identities, but
        # never another account or another resource/provider/client binding.
        for linked_identity in links:
            evidence = db.get(
                IntegrationEvidence,
                binding_id(oauth, member.user_id, linked_identity.id),
            )
            if evidence:
                observed = timestamp(evidence.last_authenticated_at)
                verified = timestamp(evidence.last_verified_at)
                if observed and (
                    authenticated_at is None or observed > authenticated_at
                ):
                    authenticated_at = observed
                if verified and (verified_at is None or verified > verified_at):
                    verified_at = verified
    except ValueError:
        pass
    identity_ready = any(link.enabled for link in links)
    disabled = not member.agent_enabled or (bool(links) and not identity_ready)
    status = (
        "disabled"
        if disabled
        else "not_configured"
        if not ready or not identity_ready
        else "verified"
        if verified_at
        else "activity_observed"
        if authenticated_at
        else "configured"
    )
    if disabled:
        next_step = "Agent access is disabled in AQ. Enable access or ask the owner to restore a revoked identity. Remove saved connections separately in ChatGPT."
    elif not ready:
        next_step = (
            "Ask the workspace owner to finish shared Auth0 and HTTPS endpoint setup."
        )
    elif not identity_ready:
        next_step = "Ask the owner to link your exact verified Auth0 issuer and subject for ChatGPT MCP. AQ sign-in uses your personal email and password; matching emails do not link identities."
    elif verified_at:
        next_step = "Historical verification records an owner-approved versioned read-back. Reauthorize in ChatGPT if future requests fail."
    else:
        next_step = "In ChatGPT on the web, open Settings → Plugins (or Apps), add the shared MCP endpoint using OAuth, and authorize your own workspace identity. Then read a permitted task, propose a small update, have an owner approve it in AQ, and read back its new value/version."
    workspace = db.get(Workspace, "workspace")
    return {
        "workspace": {
            "name": workspace.name if workspace else config.workspace_name,
            "owner": getattr(identity, "email", str(identity)),
            "role": member.role,
            "user_id": member.user_id,
            "agent_permissions": ["Read permitted records"]
            + (
                [] if member.role == "viewer" else ["Submit permitted change proposals"]
            ),
            "approval_requirement": "Only the workspace owner can approve or reject proposals.",
        },
        "integration": {
            "status": status,
            "configuration_ready": ready,
            "identity_ready": identity_ready,
            "agent_enabled": member.agent_enabled,
            "last_authenticated_request_at": authenticated_at,
            "last_successful_verification_at": verified_at,
            "endpoint": endpoint,
            "next_step": next_step,
            "setup_url": "https://chatgpt.com/",
            "disconnect_note": "Disabling or revoking in AQ blocks AQ agent access. It does not remove ChatGPT’s saved connection or revoke tokens held by Auth0/ChatGPT; remove that connection there separately.",
        },
    }

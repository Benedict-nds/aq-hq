# Shared-workspace permission matrix

This is the implemented policy target. Membership must be active on every request; project access is explicit. Agent access is the intersection of its initiating user's current permissions and proposal-only write authority.

| Capability | Owner | Member | Viewer | Personal agent |
|---|---|---|---|---|
| Projects/tasks/scopes/milestones: read | All | Assigned projects | Assigned projects | Same as initiating user |
| Create/update projects, scopes, milestones | Yes | No | No | Owner's agent: propose only |
| Create tasks; change assignment/dependencies/project | Yes | No | No | Owner's agent: propose only |
| Update existing task status, description, estimated hours, start/due dates, acceptance criteria | Yes | Assigned projects | No | Propose only if user may update |
| Read comments/replies | All | Assigned projects | Assigned projects | Same as user |
| Create/edit/delete own comments; mention eligible project members | Yes | Assigned projects | No | Propose own agent comments only |
| Read team/capacity, costing, global workload/audit | Yes | No | No | Owner's agent: read only |
| Membership, invitations, project grants, capacity-to-user links, shared integration administration | Yes | No | No | Never |
| Read proposals | All | Own, still-accessible proposals | Own, still-accessible proposals | Same as user |
| Approve/reject proposals | Yes | No | No | Never, including owner's agent |
| Personal connection evidence, disable/re-enable own agent access | Yes | Yes | Yes | Read records only; no connection administration |
| Own mention notifications | Yes | Yes | Yes | Not exposed as a tool |

No extra permissions or workspace-wide grants are implied. Team records remain planning data until an owner explicitly links one to an account; linking grants no project access. There is one shared workspace in this application. Member/viewer project grants do not allow access to costing, even inside an assigned project. Member task edits must preserve all fields outside the stated allowlist. Role/project changes, suspension, removal and agent disabling are checked again at proposal approval. The last active owner cannot be demoted, suspended or removed.

Every human account uses native email/password sign-in; new membership is invitation-only through a separate verified email link. Existing owner/password access is retained. Auth0 is used only for ChatGPT MCP authorization. Email equality alone never maps an OAuth identity to an existing account. OAuth identities are keyed by exact issuer + subject. A valid Auth0 token without an active membership is denied. No outbound invitation/mention email is sent; the owner copies invitation links.

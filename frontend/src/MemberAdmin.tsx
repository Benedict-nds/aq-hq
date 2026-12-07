import IdentityLinkSettings from "./IdentityLinkSettings";
import EmailDeliveryCard from "./EmailDeliveryCard";
import { useEffect, useState, useRef } from "react";
import { api, type Row } from "./api";
type Member = {
  id: string;
  user_id: string;
  email: string;
  role: string;
  status: string;
  version: number;
  project_ids: string[];
  capacity_record_id: string | null;
};
type Invite = {
  id: string;
  email: string;
  role: string;
  status: string;
  expires_at: number;
};
export default function MemberAdmin() {
  const [members, setMembers] = useState<Member[]>([]),
    [projects, setProjects] = useState<Row[]>([]),
    [team, setTeam] = useState<Row[]>([]),
    [invites, setInvites] = useState<Invite[]>([]);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true),
    [email, setEmail] = useState(""),
    [role, setRole] = useState("member"),
    [grants, setGrants] = useState<string[]>([]),
    [link, setLink] = useState(""),
    [notice, setNotice] = useState("");
  const [sendEmail, setSendEmail] = useState(false);
  const invitationKey = useRef(crypto.randomUUID());
  const [editing, setEditing] = useState<Member | null>(null);
  async function load() {
    setLoading(true);
    try {
      const [m, p, t, i] = await Promise.all([
        api<Member[]>("/members"),
        api<Row[]>("/records/projects"),
        api<Row[]>("/records/team"),
        api<Invite[]>("/invitations"),
      ]);
      setMembers(m);
      setProjects(p);
      setTeam(t);
      setInvites(i);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function action(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section
      className="panel settings-card membership-admin"
      aria-labelledby="members-title"
    >
      <h2 id="members-title">Workspace administration</h2>
      <p>
        Invite individual accounts and assign project access. Capacity records
        grant no account access.
      </p>
      {loading && <p role="status">Loading members…</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="inline-notice" role="status">
          {notice}
        </p>
      )}
      <form
        className="comment-composer"
        onSubmit={(e) => {
          e.preventDefault();
          void action(async () => {
            const result = await api<{
              invitation_link: string | null;
              reused?: boolean;
            }>("/invitations", {
              method: "POST",
              body: JSON.stringify({
                email,
                role,
                project_ids: grants,
                send_email: sendEmail,
                request_key: invitationKey.current,
              }),
            });
            setLink(result.invitation_link || "");
            invitationKey.current = crypto.randomUUID();
            setEmail("");
            setNotice(
              result.reused
                ? "This invitation was already created; no duplicate email was requested. Check its delivery status below."
                : sendEmail
                  ? "Invitation created and email delivery requested. Provider acceptance and inbox arrival are separate checks."
                  : "Invitation created. Copy and share the link privately. No email was sent.",
            );
          });
        }}
      >
        <h3>Invite a teammate</h3>
        <label className="invitation-email-choice">
          <input
            type="checkbox"
            checked={sendEmail}
            onChange={(e) => setSendEmail(e.target.checked)}
          />
          Email this invitation through the configured provider
        </label>
        <label>
          Invitation email
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Invitation role
          <select value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="member">Member</option>
            <option value="viewer">Viewer</option>
            <option value="owner">Owner</option>
          </select>
        </label>
        <label>
          Invitation projects
          <select
            multiple
            value={grants}
            onChange={(e) =>
              setGrants(Array.from(e.target.selectedOptions, (o) => o.value))
            }
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.data.name}
              </option>
            ))}
          </select>
        </label>
        <small>
          Owner access covers all projects. Invitations expire in 48 hours and
          can be used once.
        </small>
        <button className="primary" disabled={busy}>
          {sendEmail ? "Create and email invitation" : "Create invitation link"}
        </button>
      </form>
      {link && (
        <div className="comment-composer">
          <label>
            New invitation link
            <input readOnly value={link} />
          </label>
          <button
            className="secondary"
            disabled={busy}
            onClick={() =>
              void action(async () => {
                await navigator.clipboard.writeText(link);
                setNotice("Invitation link copied.");
              })
            }
          >
            Copy invitation link
          </button>
        </div>
      )}
      <EmailDeliveryCard />
      <IdentityLinkSettings />
      <h3>Members</h3>
      {members.map((member) => (
        <div className="member-row" key={member.id}>
          <strong>{member.email}</strong>
          <span className={`badge ${member.status}`}>
            {member.role} · {member.status}
          </span>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => setEditing({ ...member })}
          >
            Manage {member.email}
          </button>
        </div>
      ))}
      {editing && (
        <form
          className="comment-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              await api("/members/" + editing.id, {
                method: "PUT",
                body: JSON.stringify({
                  role: editing.role,
                  status: editing.status,
                  project_ids: editing.project_ids,
                  expected_version: editing.version,
                }),
              });
              setEditing(null);
              setNotice(
                "Membership updated. Current permissions are rechecked on every request.",
              );
            });
          }}
        >
          <h3>Manage {editing.email}</h3>
          <label>
            Member role
            <select
              value={editing.role}
              onChange={(e) => setEditing({ ...editing, role: e.target.value })}
            >
              <option value="owner">Owner</option>
              <option value="member">Member</option>
              <option value="viewer">Viewer</option>
            </select>
          </label>
          <label>
            Membership status
            <select
              value={editing.status}
              onChange={(e) =>
                setEditing({ ...editing, status: e.target.value })
              }
            >
              <option value="active">Active</option>
              <option value="suspended">Suspended</option>
              <option value="removed">Removed</option>
            </select>
          </label>
          <label>
            Assigned projects
            <select
              multiple
              value={editing.project_ids}
              onChange={(e) =>
                setEditing({
                  ...editing,
                  project_ids: Array.from(
                    e.target.selectedOptions,
                    (o) => o.value,
                  ),
                })
              }
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.data.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Linked capacity record
            <select
              value={editing.capacity_record_id || ""}
              onChange={(e) => {
                const recordId = e.target.value;
                void action(async () => {
                  if (recordId)
                    await api("/capacity-links/" + recordId, {
                      method: "PUT",
                      body: JSON.stringify({ user_id: editing.user_id }),
                    });
                  else if (editing.capacity_record_id)
                    await api("/capacity-links/" + editing.capacity_record_id, {
                      method: "PUT",
                      body: JSON.stringify({ user_id: null }),
                    });
                  setEditing({
                    ...editing,
                    capacity_record_id: recordId || null,
                  });
                });
              }}
            >
              <option value="">Unlinked</option>
              {team.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.data.name}
                </option>
              ))}
            </select>
          </label>
          <div className="comment-actions">
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => setEditing(null)}
            >
              Cancel membership changes
            </button>
            <button className="primary" disabled={busy}>
              Save membership
            </button>
          </div>
        </form>
      )}
      <h3>Invitations</h3>
      {!invites.length && <p className="muted">No invitations yet.</p>}
      {invites.map((i) => (
        <div className="member-row" key={i.id}>
          <span>
            {i.email} · {i.role} · {i.status}
          </span>
          {i.status === "pending" && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await api("/invitations/" + i.id + "/cancel", {
                    method: "POST",
                  });
                  setNotice("Invitation cancelled.");
                })
              }
            >
              Cancel invitation for {i.email}
            </button>
          )}
        </div>
      ))}
    </section>
  );
}

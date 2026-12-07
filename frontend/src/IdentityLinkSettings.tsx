import { useRef, useState } from "react";
import { api } from "./api";
import Modal from "./Modal";

type Context = {
  user_id: string;
  role: string;
  workspace_id: string;
  issuer: string | null;
  identities: {
    id: string;
    issuer: string;
    subject: string;
    enabled: boolean;
  }[];
};
type Link = { user_id: string; issuer: string; subject: string };
export default function IdentityLinkSettings() {
  const [open, setOpen] = useState(false),
    [context, setContext] = useState<Context | null>(null);
  const [subject, setSubject] = useState(""),
    [review, setReview] = useState<Link | null>(null);
  const [confirmed, setConfirmed] = useState(false),
    [busy, setBusy] = useState(false);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const pending = useRef(false);
  const generation = useRef(0);
  async function loadContext() {
    const result = await api<Context>("/members/identity-link-context");
    if (
      result.role !== "owner" ||
      !result.user_id ||
      result.workspace_id !== "workspace" ||
      !Array.isArray(result.identities)
    )
      throw new Error(
        "An active owner session is required to review identity links.",
      );
    return result;
  }
  async function show() {
    const request = ++generation.current;
    setOpen(true);
    setError("");
    setReview(null);
    setSubject("");
    setContext(null);
    setConfirmed(false);
    setBusy(true);
    try {
      const value = await loadContext();
      if (request === generation.current) setContext(value);
    } catch (e) {
      if (request === generation.current) setError((e as Error).message);
    } finally {
      if (request === generation.current) setBusy(false);
    }
  }
  function close() {
    if (pending.current) return;
    generation.current++;
    setOpen(false);
    setReview(null);
    setConfirmed(false);
    setSubject("");
    setError("");
    setContext(null);
  }
  async function apply() {
    if (!review || !confirmed || pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const current = await loadContext();
      if (
        current.user_id !== review.user_id ||
        current.issuer !== review.issuer
      )
        throw new Error(
          "Your account or configured issuer changed. Close and review the link again.",
        );
      await api("/members/identity-link", {
        method: "POST",
        body: JSON.stringify(review),
      });
      setNotice(
        "Explicit identity link saved and audited. Roles and project grants are unchanged. Refresh connection status; a live ChatGPT verification is still required.",
      );
      setOpen(false);
      setSubject("");
      setReview(null);
      setConfirmed(false);
      setContext(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  return (
    <section
      className="identity-link-settings"
      aria-labelledby="identity-link-title"
    >
      <h3 id="identity-link-title">ChatGPT identity authorization</h3>
      <p className="muted">
        Explicitly authorize an Auth0 identity for your signed-in AQ account. No
        email matching or role changes.
      </p>
      <button
        type="button"
        className="secondary"
        aria-haspopup="dialog"
        onClick={() => void show()}
      >
        Link my ChatGPT identity
      </button>
      {notice && <p role="status">{notice}</p>}
      {open && (
        <Modal
          title="Review ChatGPT identity link"
          className="identity-link-modal"
          onClose={close}
          canClose={!pending.current}
        >
          <div className="detail-body">
            {busy && !context && (
              <p role="status">Verifying your AQ owner session…</p>
            )}
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            {context && !review && (
              <form
                className="comment-composer"
                onSubmit={(e) => {
                  e.preventDefault();
                  setError("");
                  if (!context.issuer) {
                    setError(
                      "The server's MCP OAuth issuer must be configured before linking.",
                    );
                    return;
                  }
                  if (
                    !subject ||
                    subject.length > 255 ||
                    /[\s\0]/.test(subject)
                  ) {
                    setError(
                      "Enter the exact Auth0 User ID without spaces. Do not enter an email, token or password.",
                    );
                    return;
                  }
                  setReview({
                    user_id: context.user_id,
                    issuer: context.issuer,
                    subject,
                  });
                  setConfirmed(false);
                }}
              >
                <p>
                  Target account ID comes from your current authenticated AQ
                  owner session.
                </p>
                <label>
                  AQ account ID
                  <input readOnly value={context.user_id} />
                </label>
                <label>
                  Configured Auth0 issuer
                  <input readOnly value={context.issuer || "Not configured"} />
                </label>
                <label>
                  Exact Auth0 User ID
                  <input
                    required
                    maxLength={255}
                    value={subject}
                    autoComplete="off"
                    spellCheck={false}
                    placeholder="provider|exact-user-id"
                    onChange={(e) => setSubject(e.target.value)}
                  />
                </label>
                <small>
                  Copy the User ID from the intended Auth0 tenant's verified
                  user profile. This is an identifier, not a secret. Never paste
                  a token or password.
                </small>
                <h3>Existing identity links</h3>
                {context.identities.length ? (
                  <ul>
                    {context.identities.map((item) => (
                      <li key={item.id}>
                        <code>{item.issuer}</code> · <code>{item.subject}</code>{" "}
                        · {item.enabled ? "Enabled" : "Disabled"}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>No identities linked to this AQ account.</p>
                )}
                <button className="primary" disabled={busy || !context.issuer}>
                  Review exact link
                </button>
              </form>
            )}
            {review && (
              <div className="identity-link-review">
                <p>
                  Review the exact authorization below. Nothing has been saved
                  yet.
                </p>
                <pre>{JSON.stringify(review, null, 2)}</pre>
                <p>
                  Existing identity links, native credentials, roles and project
                  grants stay unchanged. This identity may read permitted
                  records and submit proposals; only a human owner can approve
                  or reject them.
                </p>
                {context?.identities.some(
                  (item) =>
                    item.issuer === review.issuer &&
                    item.subject === review.subject &&
                    !item.enabled,
                ) && (
                  <p className="callout">
                    This existing identity is disabled. Confirming will
                    explicitly re-enable it.
                  </p>
                )}
                <label className="identity-link-confirm">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    disabled={busy}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  I authorize this exact issuer and subject to access my
                  signed-in AQ account through MCP.
                </label>
                <div className="comment-actions">
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => {
                      setReview(null);
                      setConfirmed(false);
                      setError("");
                    }}
                  >
                    Back to edit
                  </button>
                  <button
                    type="button"
                    className="primary"
                    disabled={!confirmed || busy}
                    onClick={() => void apply()}
                  >
                    {busy ? "Saving identity link…" : "Link reviewed identity"}
                  </button>
                </div>
              </div>
            )}
            <button
              type="button"
              className="secondary"
              disabled={pending.current}
              onClick={close}
            >
              Cancel identity linking
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}

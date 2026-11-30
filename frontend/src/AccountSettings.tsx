import { useRef, useState, type FormEvent } from "react";
import Modal from "./Modal";
import PasswordField from "./PasswordField";
import { passwordError } from "./passwordPolicy";
import { api } from "./api";

export default function AccountSettings({
  onPasswordChanged,
}: {
  onPasswordChanged: (message: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const pending = useRef(false);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending.current) return;
    setError("");
    const invalid = passwordError(password);
    if (invalid) {
      setError(invalid);
      return;
    }
    if (password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    pending.current = true;
    setBusy(true);
    try {
      const result = await api<{ message: string }>("/auth/password/change", {
        method: "POST",
        body: JSON.stringify({
          current_password: current,
          new_password: password,
          password_confirmation: confirmation,
        }),
      });
      setCurrent("");
      setPassword("");
      setConfirmation("");
      setSuccess(result.message);
      setOpen(false);
      sessionStorage.removeItem("aq-token");
      onPasswordChanged(result.message);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  function close() {
    if (pending.current) return;
    setOpen(false);
    setCurrent("");
    setPassword("");
    setConfirmation("");
    setError("");
  }
  return (
    <section
      className="panel settings-card account-settings"
      aria-labelledby="account-title"
    >
      <h2 id="account-title">Account</h2>
      <p className="muted">Manage your personal AQ password.</p>
      <button
        type="button"
        className="secondary"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => {
          setSuccess("");
          setOpen(true);
        }}
      >
        Change password
      </button>
      {success && <p role="status">{success}</p>}
      {open && (
        <Modal
          title="Change password"
          className="account-password-modal"
          onClose={close}
          canClose={!busy}
        >
          <div className="detail-body">
            <p className="muted">
              You’ll need to sign in again on all devices after saving.
            </p>
            <form
              className="account-password-form"
              onSubmit={submit}
              aria-busy={busy}
            >
              <PasswordField
                label="Current password"
                autoComplete="current-password"
                required
                maxLength={1024}
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
                disabled={busy}
              />
              <PasswordField
                label="New password"
                autoComplete="new-password"
                required
                minLength={8}
                maxLength={128}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={busy}
              />
              <PasswordField
                label="Confirm new password"
                autoComplete="new-password"
                required
                minLength={8}
                maxLength={128}
                value={confirmation}
                onChange={(e) => setConfirmation(e.target.value)}
                disabled={busy}
              />
              <small>
                Use 8–128 characters. Spaces are allowed; a long, unique
                passphrase works well.
              </small>
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
              <div className="account-password-actions">
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={close}
                >
                  Cancel
                </button>
                <button className="primary" type="submit" disabled={busy}>
                  {busy ? "Saving password…" : "Save password"}
                </button>
              </div>
            </form>
          </div>
        </Modal>
      )}
    </section>
  );
}

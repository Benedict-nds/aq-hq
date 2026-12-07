import { useEffect, useRef, useState, type FormEvent } from "react";
import PasswordField from "./PasswordField";
import { passwordError } from "./passwordPolicy";
import { api } from "./api";
export default function AuthPage({
  route,
  notice,
  onLogin,
  onPasswordChanged,
}: {
  route: string;
  notice?: string;
  onLogin: () => void;
  onPasswordChanged: () => void;
}) {
  const mode = route.startsWith("#invite=")
    ? "invite"
    : route.startsWith("#reset=") || route.startsWith("#enroll=")
      ? "password"
      : route === "#forgot"
        ? "forgot"
        : "login";
  const token = route.includes("=") ? route.slice(route.indexOf("=") + 1) : "";
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [confirmation, setConfirmation] = useState(""),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false),
    [checking, setChecking] = useState(mode === "password"),
    [valid, setValid] = useState(false),
    [purpose, setPurpose] = useState("reset"),
    [saved, setSaved] = useState(false);
  useEffect(() => {
    let active = true;
    setError("");
    setMessage("");
    setPassword("");
    setConfirmation("");
    setSaved(false);
    setValid(false);
    setChecking(mode === "password");
    if (mode === "password") {
      api<{ valid: boolean; purpose: string }>("/auth/password/check", {
        method: "POST",
        body: JSON.stringify({ token }),
      })
        .then((r) => {
          if (active) {
            setValid(r.valid);
            setPurpose(r.purpose);
          }
        })
        .catch((e) => {
          if (active) setError(e.message);
        })
        .finally(() => {
          if (active) setChecking(false);
        });
    }
    return () => {
      active = false;
    };
  }, [route]);
  const pending = useRef(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (pending.current) return;
    setError("");
    setMessage("");
    if (mode === "password" && passwordError(password)) {
      setError(passwordError(password));
      return;
    }
    if (mode === "password" && password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    pending.current = true;
    setBusy(true);
    try {
      if (mode === "login") {
        const r = await api<{ access_token: string }>("/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
        sessionStorage.setItem("aq-token", r.access_token);
        location.hash = "overview";
        onLogin();
      } else if (mode === "password") {
        const r = await api<{ message: string }>("/auth/password/set", {
          method: "POST",
          body: JSON.stringify({
            token,
            password,
            password_confirmation: confirmation,
          }),
        });
        setMessage(r.message);
        setSaved(true);
        setPassword("");
        setConfirmation("");
        onPasswordChanged();
      } else {
        const r = await api<{ message: string }>(
          mode === "invite"
            ? "/auth/enrollment/request"
            : "/auth/password/forgot",
          {
            method: "POST",
            body: JSON.stringify({
              email,
              ...(mode === "invite" ? { invitation_token: token } : {}),
            }),
          },
        );
        setMessage(r.message);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  const title =
    mode === "login"
      ? "Sign in"
      : mode === "invite"
        ? "Accept your invitation"
        : mode === "forgot"
          ? "Forgot password?"
          : purpose === "enrollment"
            ? "Set your password"
            : "Reset your password";
  return (
    <div className="login">
      <div className="login-story">
        <div className="brand">
          <img className="logo" src="/aetherqore-logo-login.svg" alt="" />
          <strong>
            AetherQore<span>WORKSPACE</span>
          </strong>
        </div>
        <div>
          <h1>Product &amp; project management</h1>
          <p>
            Manage project scope, track delivery, and review agent proposals.
          </p>
        </div>
      </div>
      <div className="login-form">
        <form onSubmit={submit}>
          <h2>{title}</h2>
          {notice && mode === "login" && <p role="status">{notice}</p>}
          <p>
            {mode === "login"
              ? "Sign in to your company workspace."
              : mode === "invite"
                ? "Verify ownership of the invited email, then choose your own password."
                : mode === "forgot"
                  ? "Enter your own email address to request a password link."
                  : "Choose a unique password for your personal AQ account."}
          </p>
          {(mode === "login" || mode === "forgot" || mode === "invite") && (
            <label>
              Email address
              <input
                required
                type="email"
                autoComplete="username"
                maxLength={254}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={busy}
              />
            </label>
          )}
          {(mode === "login" || (mode === "password" && valid && !saved)) && (
            <PasswordField
              key={mode + route}
              label={mode === "login" ? "Password" : "New password"}
              required
              autoComplete={
                mode === "login" ? "current-password" : "new-password"
              }
              minLength={mode === "password" ? 8 : undefined}
              maxLength={mode === "password" ? 128 : 1024}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={busy}
            />
          )}
          {mode === "password" && valid && !saved && (
            <>
              <PasswordField
                key={route}
                label="Confirm new password"
                required
                autoComplete="new-password"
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
            </>
          )}
          {checking && <p role="status">Checking your link…</p>}
          {mode === "password" && !checking && !valid && !error && !saved && (
            <p className="error" role="alert">
              This password link has expired or is invalid. Request a new link
              to continue.
            </p>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {message && <p role="status">{message}</p>}
          {(mode !== "password" || (valid && !saved)) && (
            <button className="primary" disabled={busy || checking}>
              {busy
                ? "Please wait…"
                : mode === "login"
                  ? "Open workspace"
                  : mode === "invite"
                    ? "Request verification email"
                    : mode === "forgot"
                      ? "Request password link"
                      : "Save password"}
            </button>
          )}
          {mode === "login" ? (
            <a className="settings-link" href="#forgot">
              Forgot password?
            </a>
          ) : (
            <a className="settings-link" href="#sign-in">
              Return to sign in
            </a>
          )}
          {mode === "password" &&
            route.startsWith("#enroll=") &&
            !checking &&
            !valid && (
              <p>
                Reopen your original invitation to request another verification
                email, or ask the owner for a new invitation.
              </p>
            )}
          {mode === "password" && !checking && !saved && (
            <a className="settings-link" href="#forgot">
              Request a new password link
            </a>
          )}
        </form>
      </div>
    </div>
  );
}

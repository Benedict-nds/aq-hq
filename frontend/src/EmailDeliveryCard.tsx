import { useEffect, useState } from "react";
import { api } from "./api";
type Status = {
  configured: boolean;
  last_smtp_accepted_at?: string | null;
  last_provider_accepted_at?: string | null;
  provider?: string;
  last_failure_at: string | null;
  failure_code: string | null;
  note: string;
};
export default function EmailDeliveryCard() {
  const [data, setData] = useState<Status | null>(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    setError("");
    try {
      setData(await api<Status>("/workspace/email-status"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  return (
    <section className="email-status">
      <h3>Email delivery</h3>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {busy && <p role="status">Checking email delivery…</p>}
      {data && (
        <>
          <p>{data.configured ? "Configured" : "Not configured"}</p>
          {!data.configured && (
            <p>
              Configure email delivery before teammates can verify invitations
              or recover passwords. No verification or recovery emails can be
              sent yet.
            </p>
          )}
          <p>
            Last provider acceptance:{" "}
            {data.last_provider_accepted_at || data.last_smtp_accepted_at
              ? new Date(
                  (data.last_provider_accepted_at ||
                    data.last_smtp_accepted_at)!,
                ).toLocaleString()
              : "None recorded"}
          </p>
          {data.failure_code && (
            <p role="alert">
              Last delivery issue: {data.failure_code.replaceAll("_", " ")}.
              Check the email provider configuration.
            </p>
          )}
          <small>{data.note}</small>
        </>
      )}
      <button
        type="button"
        className="secondary"
        disabled={busy}
        onClick={() => void load()}
      >
        Refresh email status
      </button>
    </section>
  );
}

import { GitHubSettings } from "./GitHubIntegration";
import AccountSettings from "./AccountSettings";
import MemberAdmin from "./MemberAdmin";
import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Layers3,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { api } from "./api";

export type WorkspaceSettingsData = {
  workspace: {
    role?: string;
    user_id?: string;
    name: string;
    owner: string;
    agent_permissions: string[];
    approval_requirement: string;
  };
  integration: {
    status:
      | "not_configured"
      | "configured"
      | "activity_observed"
      | "verified"
      | "disabled";
    endpoint?: string | null;
    agent_enabled?: boolean;
    identity_ready?: boolean;
    disconnect_note?: string;
    setup_url?: string;
    configuration_ready: boolean;
    last_authenticated_request_at: string | null;
    last_successful_verification_at: string | null;
    next_step: string;
  };
};

function EvidenceTime({
  value,
  empty,
}: {
  value: string | null;
  empty: string;
}) {
  if (!value) return <>{empty}</>;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return <>Unavailable</>;
  return (
    <time dateTime={value}>
      {parsed.toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      })}
    </time>
  );
}

export default function WorkspaceSettings({
  onPasswordChanged = () => {},
}: {
  onPasswordChanged?: (message: string) => void;
}) {
  const [data, setData] = useState<WorkspaceSettingsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setData(null);
    api<WorkspaceSettingsData>("/workspace/settings")
      .then((result) => {
        if (active) setData(result);
      })
      .catch((failure: Error) => {
        if (active)
          setError(
            failure.message || "Workspace settings could not be loaded.",
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [revision]);

  const [managing, setManaging] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [notice, setNotice] = useState("");
  async function toggleAgent() {
    if (!data) return;
    setActionBusy(true);
    setError("");
    try {
      await api("/integration/agent-access", {
        method: "POST",
        body: JSON.stringify({ enabled: !data.integration.agent_enabled }),
      });
      setRevision((r) => r + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setActionBusy(false);
    }
  }
  const isOwner = data?.workspace.role === "owner";
  const status = data?.integration.status;
  const labels = {
    disabled: "Disabled",
    not_configured: "Setup incomplete",
    configured: "Configured",
    activity_observed: "Activity observed",
    verified: "Verified",
  };
  return (
    <div className="workspace-settings" aria-busy={loading}>
      <AccountSettings onPasswordChanged={onPasswordChanged} />
      <div className="settings-toolbar">
        <p>Manage workspace access and review integration evidence.</p>
        <button
          className="secondary"
          onClick={() => setRevision((value) => value + 1)}
          disabled={loading}
        >
          {loading ? (
            <LoaderCircle size={16} className="spin" />
          ) : (
            <RefreshCw size={16} />
          )}
          {loading ? "Checking status…" : "Refresh status"}
        </button>
      </div>
      {loading && (
        <section className="panel settings-card" role="status">
          <p>Loading workspace settings…</p>
        </section>
      )}
      {error && (
        <div className="error" role="alert">
          <AlertTriangle size={18} />
          <p>Settings are unavailable. {error} Refresh status to try again.</p>
        </div>
      )}
      {data && (
        <div className="settings-grid">
          <section
            className="panel settings-card"
            aria-labelledby="workspace-access-title"
          >
            <ShieldCheck size={24} />
            <h2 id="workspace-access-title">Workspace &amp; access</h2>
            <dl>
              <dt>Workspace</dt>
              <dd>{data.workspace.name}</dd>
              <dt>Signed-in account</dt>
              <dd>{data.workspace.owner}</dd>
              {data.workspace.role && (
                <>
                  <dt>Your role</dt>
                  <dd>{data.workspace.role}</dd>
                </>
              )}
              <dt>Agent permissions</dt>
              <dd>{data.workspace.agent_permissions.join(" · ")}</dd>
              <dt>Approval requirements</dt>
              <dd>{data.workspace.approval_requirement}</dd>
            </dl>
            {isOwner && (
              <div className="settings-actions">
                <a className="settings-link" href="#activity">
                  <Activity size={16} />
                  View audit history
                </a>
                <button
                  className="secondary"
                  onClick={() => setManaging((v) => !v)}
                >
                  {managing ? "Hide member management" : "Manage members"}
                </button>
              </div>
            )}
          </section>
          <section
            className="panel settings-card"
            aria-labelledby="chatgpt-integration-title"
          >
            <Layers3 size={24} />
            <div className="settings-heading">
              <h2 id="chatgpt-integration-title">My ChatGPT connection</h2>
              <span
                className={`badge ${status === "verified" ? "confirmed" : status === "activity_observed" ? "review" : "pending"}`}
              >
                {labels[data.integration.status]}
              </span>
            </div>
            <dl>
              <dt>Configuration readiness</dt>
              <dd>
                {data.integration.configuration_ready
                  ? "Ready"
                  : "Setup incomplete"}
              </dd>
              {typeof data.integration.identity_ready === "boolean" && (
                <>
                  <dt>My identity authorization</dt>
                  <dd>
                    {data.integration.identity_ready
                      ? "Mapped"
                      : "Setup incomplete"}
                  </dd>
                </>
              )}
              <dt>Last authenticated MCP request</dt>
              <dd>
                <EvidenceTime
                  value={data.integration.last_authenticated_request_at}
                  empty="No activity recorded"
                />
              </dd>
              <dt>Last successful end-to-end verification</dt>
              <dd>
                <EvidenceTime
                  value={data.integration.last_successful_verification_at}
                  empty="Not yet verified"
                />
              </dd>
            </dl>
            {data.integration.endpoint && (
              <div className="comment-composer">
                <label>
                  Shared MCP endpoint
                  <input readOnly value={data.integration.endpoint} />
                </label>
                <button
                  className="secondary"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(
                        data.integration.endpoint!,
                      );
                      setNotice("Endpoint copied.");
                    } catch {
                      setError(
                        "Copy was unavailable. Select the endpoint and copy it manually.",
                      );
                    }
                  }}
                >
                  Copy endpoint
                </button>
              </div>
            )}
            <div className="settings-actions integration-actions">
              {data.integration.setup_url && (
                <a
                  className="settings-link"
                  href={data.integration.setup_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open ChatGPT setup
                </a>
              )}
              {typeof data.integration.agent_enabled === "boolean" && (
                <button
                  className="secondary"
                  disabled={actionBusy}
                  onClick={() => void toggleAgent()}
                >
                  {data.integration.agent_enabled
                    ? "Disable my agent access"
                    : "Enable my agent access"}
                </button>
              )}
              <p className="muted integration-note">
                {data.integration.disconnect_note}
              </p>
            </div>
            {notice && <p role="status">{notice}</p>}
            <div className="callout">
              <ShieldCheck size={18} />
              <p>{data.integration.next_step}</p>
            </div>
            <p className="settings-evidence-note">
              Configuration and activity do not confirm a working ChatGPT
              connection. Verification records an owner-approved change read
              back through the authorized integration; it does not indicate
              current availability.
            </p>
            <a className="settings-link" href="#approvals">
              Review agent proposals
            </a>
          </section>
        </div>
      )}
      <GitHubSettings />
      {isOwner && managing && <MemberAdmin />}
    </div>
  );
}

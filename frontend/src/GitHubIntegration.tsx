import { Github, ChevronDown, Link2, Plus, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Row } from "./api";

type Identity = { id: string; login: string; expires_at: number };
type Config = {
  configured: boolean;
  owner: boolean;
  identity: Identity | null;
  callback_url: string;
  webhook_url: string;
};
type Repository = {
  id: string;
  full_name: string;
  version: number;
  synced_at: string | null;
  error: string | null;
  data: { pulls?: Pull[]; issues?: Item[]; workflows?: Run[]; limits?: string };
};
type Item = { number: number; title: string; state: string };
type Pull = Item & {
  requested_reviewers?: { id: string; login: string }[];
  requested_teams?: string[];
  review_status: string;
  merge_status: string;
  merged: boolean;
  commit_status?: string;
  checks?: { name: string; status: string; conclusion: string | null }[];
};
type Run = {
  id: number;
  name: string;
  status: string;
  conclusion: string | null;
};
const post = (data?: unknown) => ({
  method: "POST",
  ...(data === undefined ? {} : { body: JSON.stringify(data) }),
});
const readable = (value: string) => value.replaceAll("_", " ");

export function GitHubSettings() {
  const [config, setConfig] = useState<Config | null>(null),
    [pending, setPending] = useState<
      { id: string; github_id: string; login: string; aq_user_id: string }[]
    >([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const working = useRef(false);
  async function load() {
    setConfig(await api<Config>("/github/settings"));
    setPending(await api<typeof pending>("/github/identity/pending"));
  }
  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, []);
  async function action(run: () => Promise<void>) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      await run();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  return (
    <section className="panel settings-card github-section">
      <h2>GitHub integration</h2>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!config ? (
        <p role="status">Loading GitHub settings…</p>
      ) : (
        <>
          <p>
            {config.configured
              ? "App configuration ready"
              : "Setup incomplete — an owner must configure the GitHub App on the server. See the deployment guide."}
          </p>
          <p>
            {config.identity
              ? `Linked as ${config.identity.login} · ${config.identity.expires_at * 1000 <= Date.now() ? "Authorization expired" : "Authorization expires " + new Date(config.identity.expires_at * 1000).toLocaleString()}`
              : "Your GitHub identity is not linked."}
          </p>
          <p className="muted">
            A verified GitHub identity and access to the selected repository are
            required in addition to AQ project access. Linking does not change
            your AQ role.
          </p>
          {config.configured && (
            <div className="github-actions">
              <button
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    const result = await api<{ url: string }>(
                      "/github/identity/start",
                      post(),
                    );
                    const url = new URL(result.url);
                    if (
                      url.origin !== "https://github.com" ||
                      url.pathname !== "/login/oauth/authorize"
                    )
                      throw Error("Unexpected authorization destination");
                    window.location.assign(result.url);
                  })
                }
              >
                {config.identity
                  ? "Renew GitHub authorization"
                  : "Link my GitHub identity"}
              </button>
              {config.identity && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      await api("/github/identity", { method: "DELETE" });
                    })
                  }
                >
                  Disconnect my GitHub identity
                </button>
              )}
            </div>
          )}
          {pending.map((p) => (
            <section
              className="github-review"
              aria-labelledby={`github-review-${p.id}`}
              key={p.id}
            >
              <div className="github-review-heading">
                <span className="github-review-icon">
                  <Github size={22} aria-hidden="true" />
                </span>
                <div>
                  <h3 id={`github-review-${p.id}`}>
                    Confirm verified GitHub identity
                  </h3>
                  <p className="muted">
                    Review the accounts below before linking.
                  </p>
                </div>
              </div>
              <dl className="github-review-accounts">
                <div className="github-review-account">
                  <dt>GitHub account</dt>
                  <dd>{p.login}</dd>
                </div>
                <div>
                  <dt>GitHub ID</dt>
                  <dd>
                    <code>{p.github_id}</code>
                  </dd>
                </div>
                <div>
                  <dt>AQ account ID</dt>
                  <dd>
                    <code>{p.aq_user_id}</code>
                  </dd>
                </div>
              </dl>
              <p className="muted">
                Your AQ role and project access stay unchanged.
              </p>
              <div className="github-review-actions">
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      await api(
                        "/github/identity/confirm",
                        post({ flow_id: p.id }),
                      );
                    })
                  }
                >
                  {busy ? "Linking identity…" : "Confirm this identity link"}
                </button>
              </div>
            </section>
          ))}
          {config.owner && (
            <>
              <p className="muted">
                Configure App credentials privately on the server. Link selected
                repositories from project details.
              </p>
              <dl>
                <dt>OAuth callback</dt>
                <dd className="github-url">{config.callback_url}</dd>
                <dt>Webhook</dt>
                <dd className="github-url">{config.webhook_url}</dd>
              </dl>
            </>
          )}
        </>
      )}
    </section>
  );
}

export function GitHubProject({
  projectId,
  tasks,
  owner,
  canWrite,
}: {
  projectId: string;
  tasks: Row[];
  owner: boolean;
  canWrite: boolean;
}) {
  const [repos, setRepos] = useState<Repository[]>([]),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false);
  const [installs, setInstalls] = useState<
      { id: string; account: string; repository_selection: string }[]
    >([]),
    [install, setInstall] = useState(""),
    [available, setAvailable] = useState<{ id: string; full_name: string }[]>(
      [],
    ),
    [selected, setSelected] = useState("");
  const [destination, setDestination] = useState(""),
    [taskId, setTaskId] = useState(""),
    [title, setTitle] = useState(""),
    [body, setBody] = useState(""),
    [eligible, setEligible] = useState<{ id: string; login: string }[]>([]),
    [assignees, setAssignees] = useState<string[]>([]),
    [command, setCommand] = useState<{
      id: string;
      state: string;
      result?: { number?: number; error?: string };
    } | null>(null);
  const requestKey = useRef(crypto.randomUUID()),
    working = useRef(false),
    submitted = useRef(false);
  const taskRows = tasks.filter((t) => t.data.project_id === projectId);
  async function load() {
    setRepos(await api<Repository[]>(`/github/projects/${projectId}`));
    setLoaded(true);
  }
  useEffect(() => {
    void load().catch((e) => {
      setLoaded(true);
      setError(e.message);
    });
  }, [projectId]);
  async function action(run: () => Promise<void>) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    setError("");
    try {
      await run();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      working.current = false;
      setBusy(false);
    }
  }
  async function create() {
    const repo = repos.find((r) => r.id === destination),
      task = taskRows.find((t) => t.id === taskId);
    if (!repo || !task) return;
    submitted.current = true;
    const result = await api<NonNullable<typeof command>>(
      "/github/issues",
      post({
        repository_link_id: repo.id,
        task_id: task.id,
        expected_task_version: task.version,
        expected_repository_version: repo.version,
        title,
        body,
        assignees,
        request_key: requestKey.current,
      }),
    );
    setCommand(result);
    setNotice(
      "Issue request queued. Delivery is confirmed only when its status is succeeded.",
    );
  }
  return (
    <section className="github-section github-project">
      <div className="github-project-heading">
        <div className="github-project-title">
          <span className="github-review-icon">
            <Github size={22} aria-hidden="true" />
          </span>
          <div>
            <h3>GitHub</h3>
            <p className="muted">
              Repositories, workflows, issues and pull requests.
            </p>
          </div>
        </div>
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => void action(load)}
        >
          <RefreshCw size={15} aria-hidden="true" />
          {busy ? "Loading…" : "Reload GitHub view"}
        </button>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {!loaded && <p role="status">Loading repositories…</p>}
      {loaded && !repos.length && (
        <div className="github-empty-state">
          <Link2 size={24} aria-hidden="true" />
          <div>
            <h4>No repositories to show</h4>
            <p className="muted">
              Link a selected repository below. Repository access also requires
              your GitHub identity in Settings.
            </p>
          </div>
        </div>
      )}
      {repos.map((repo) => (
        <article className="github-repository" key={repo.id}>
          <h4>{repo.full_name}</h4>
          <p className="muted">
            {repo.synced_at
              ? `Last synchronized ${new Date(repo.synced_at).toLocaleString()}`
              : "Initial synchronization pending"}
            {repo.error && ` · ${readable(repo.error)}`}
          </p>
          <div className="github-actions">
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                void action(async () => {
                  await api(`/github/repositories/${repo.id}/refresh`, post());
                  setNotice(
                    "Refresh queued. Reload this view after synchronization.",
                  );
                })
              }
            >
              Refresh repository
            </button>
            {owner && (
              <button
                className="text-btn"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    await api(`/github/repositories/${repo.id}`, {
                      method: "DELETE",
                    });
                    await load();
                  })
                }
              >
                Unlink repository
              </button>
            )}
          </div>
          <h4>Workflow runs</h4>
          {!repo.data.workflows?.length && (
            <p className="muted">No workflow runs synchronized.</p>
          )}
          <ul>
            {repo.data.workflows?.map((run) => (
              <li key={run.id}>
                {run.name} · {readable(run.conclusion || run.status)}
              </li>
            ))}
          </ul>
          <h4>Pull requests</h4>
          {!repo.data.pulls?.length && (
            <p className="muted">No pull requests synchronized.</p>
          )}
          {repo.data.pulls?.map((p) => (
            <div key={p.number} className="github-item">
              <a
                href={`https://github.com/${repo.full_name}/pull/${p.number}`}
                target="_blank"
                rel="noreferrer"
              >
                #{p.number} {p.title}
              </a>
              <p>
                {p.merged ? "Merged" : p.state} · Review:{" "}
                {readable(p.review_status)} · Merge: {readable(p.merge_status)}
              </p>
              <p>
                Requested reviewers:{" "}
                {p.requested_reviewers?.map((r) => r.login).join(", ") ||
                  "None"}
                {p.requested_teams?.length
                  ? ` · Teams: ${p.requested_teams.join(", ")}`
                  : ""}
              </p>
              <ul>
                {p.checks?.map((c, i) => (
                  <li key={i}>
                    {c.name}: {readable(c.conclusion || c.status)}
                  </li>
                ))}
              </ul>
              {p.commit_status && <p>Commit status: {p.commit_status}</p>}
              <button
                className="text-btn"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    const detail = await api<Pull>(
                      `/github/repositories/${repo.id}/pulls/${p.number}`,
                    );
                    setRepos((old) =>
                      old.map((r) =>
                        r.id === repo.id
                          ? {
                              ...r,
                              data: {
                                ...r.data,
                                pulls: r.data.pulls?.map((x) =>
                                  x.number === p.number ? detail : x,
                                ),
                              },
                            }
                          : r,
                      ),
                    );
                  })
                }
              >
                Load current reviews and checks for #{p.number}
              </button>
            </div>
          ))}
          <h4>Issues</h4>
          {!repo.data.issues?.length && (
            <p className="muted">No issues synchronized.</p>
          )}
          <ul>
            {repo.data.issues?.map((i) => (
              <li key={i.number}>
                <a
                  href={`https://github.com/${repo.full_name}/issues/${i.number}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  #{i.number} {i.title}
                </a>{" "}
                · {i.state}
              </li>
            ))}
          </ul>
          <p className="muted">{repo.data.limits}</p>
        </article>
      ))}
      {owner && (
        <details className="github-connect">
          <summary>
            <span>
              <Plus size={18} aria-hidden="true" />
              Link a selected repository
            </span>
            <ChevronDown
              size={18}
              className="github-connect-chevron"
              aria-hidden="true"
            />
          </summary>
          <div className="github-form github-connect-form">
            <p className="muted">
              Choose an App installation, then a repository available to your
              GitHub account.
            </p>
            <div className="github-connect-step">
              <span className="github-step-label">1 · App installation</span>
              <button
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void action(async () =>
                    setInstalls(
                      await api<typeof installs>("/github/installations"),
                    ),
                  )
                }
              >
                Load my App installations
              </button>
              <label>
                Installation
                <select
                  value={install}
                  disabled={busy}
                  onChange={(e) => {
                    setInstall(e.target.value);
                    setSelected("");
                    setAvailable([]);
                  }}
                >
                  <option value="">Choose installation</option>
                  {installs
                    .filter((i) => i.repository_selection === "selected")
                    .map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.account} · {i.id}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <div className="github-connect-step">
              <span className="github-step-label">2 · Selected repository</span>
              <button
                className="secondary"
                disabled={busy || !install}
                onClick={() =>
                  void action(async () =>
                    setAvailable(
                      await api<typeof available>(
                        `/github/installations/${install}/repositories`,
                      ),
                    ),
                  )
                }
              >
                Load selected repositories
              </button>
              <label>
                Repository
                <select
                  value={selected}
                  disabled={busy}
                  onChange={(e) => setSelected(e.target.value)}
                >
                  <option value="">Choose repository</option>
                  {available.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.full_name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="github-connect-footer">
              <p className="muted">
                Linking starts synchronization and may add in-app notifications.
                AQ task status stays unchanged.
              </p>
              <button
                type="button"
                className="primary"
                disabled={busy || !selected}
                onClick={() =>
                  void action(async () => {
                    await api(
                      `/github/projects/${projectId}/repositories`,
                      post({
                        installation_id: install,
                        repository_id: selected,
                      }),
                    );
                    await load();
                  })
                }
              >
                <Link2 size={16} aria-hidden="true" />
                Link repository to this project
              </button>
            </div>
          </div>
        </details>
      )}
      {canWrite && repos.length > 0 && (
        <details>
          <summary>Create GitHub issue</summary>
          <form
            className="github-form"
            onSubmit={(e) => {
              e.preventDefault();
              void action(create);
            }}
          >
            <fieldset disabled={busy || !!command || submitted.current}>
              <label>
                Destination repository
                <select
                  required
                  value={destination}
                  onChange={(e) => {
                    const id = e.target.value;
                    setDestination(id);
                    setEligible([]);
                    setAssignees([]);
                    void action(async () =>
                      setEligible(
                        await api<typeof eligible>(
                          `/github/repositories/${id}/assignees`,
                        ),
                      ),
                    );
                  }}
                >
                  <option value="">Choose destination</option>
                  {repos.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                AQ task
                <select
                  required
                  value={taskId}
                  onChange={(e) => setTaskId(e.target.value)}
                >
                  <option value="">Choose task</option>
                  {taskRows.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.data.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Issue title
                <input
                  required
                  maxLength={180}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </label>
              <label>
                Description
                <textarea
                  maxLength={10000}
                  value={body}
                  onChange={(e) => setBody(e.target.value)}
                />
              </label>
              <label>
                Eligible GitHub assignees
                <select
                  multiple
                  value={assignees}
                  onChange={(e) =>
                    setAssignees(
                      Array.from(e.target.selectedOptions, (o) => o.value),
                    )
                  }
                >
                  {eligible.map((u) => (
                    <option key={u.id} value={u.login}>
                      {u.login}
                    </option>
                  ))}
                </select>
              </label>
            </fieldset>
            <p>
              Destination:{" "}
              <strong>
                {repos.find((r) => r.id === destination)?.full_name ||
                  "Choose a repository"}
              </strong>
              . Creates an issue and links it to the selected AQ task.
            </p>
            <button
              disabled={
                busy || !!command || !destination || !taskId || !title.trim()
              }
            >
              {busy
                ? "Submitting…"
                : submitted.current
                  ? "Retry same issue request"
                  : "Create issue"}
            </button>
          </form>
          {command && (
            <div role="status">
              <p>
                Issue request: {command.state}
                {command.result?.number ? ` · #${command.result.number}` : ""}
                {command.result?.error
                  ? ` · ${readable(command.result.error)}`
                  : ""}
              </p>
              <button
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void action(async () =>
                    setCommand(
                      await api<NonNullable<typeof command>>(
                        `/github/commands/${command.id}`,
                      ),
                    ),
                  )
                }
              >
                Check delivery status
              </button>
              {command.state === "succeeded" && (
                <button
                  className="text-btn"
                  onClick={() => {
                    setCommand(null);
                    submitted.current = false;
                    requestKey.current = crypto.randomUUID();
                    setTitle("");
                    setBody("");
                  }}
                >
                  Start another issue
                </button>
              )}
            </div>
          )}
        </details>
      )}
    </section>
  );
}

export function GitHubTask({
  task,
  canWrite,
}: {
  task: Row;
  canWrite: boolean;
}) {
  const [links, setLinks] = useState<
      {
        id: string;
        full_name: string;
        kind: string;
        number: number;
        url: string;
      }[]
    >([]),
    [repos, setRepos] = useState<Repository[]>([]),
    [repo, setRepo] = useState(""),
    [kind, setKind] = useState("issue"),
    [number, setNumber] = useState(""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const working = useRef(false);
  async function load() {
    setLinks(await api<typeof links>(`/github/tasks/${task.id}`));
    setRepos(
      await api<Repository[]>(`/github/projects/${task.data.project_id}`),
    );
  }
  useEffect(() => {
    void load().catch((e) => setError(e.message));
  }, [task.id]);
  return (
    <section className="github-section">
      <h3>GitHub links</h3>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!links.length && (
        <p className="muted">No accessible issues or pull requests linked.</p>
      )}
      <ul>
        {links.map((l) => (
          <li key={l.id}>
            <a
              href={`https://github.com/${l.full_name}/${l.kind === "pr" ? "pull" : "issues"}/${l.number}`}
              target="_blank"
              rel="noreferrer"
            >
              {l.full_name} · {l.kind === "pr" ? "PR" : "Issue"} #{l.number}
            </a>
          </li>
        ))}
      </ul>
      {canWrite && repos.length > 0 && (
        <form
          className="github-form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (working.current) return;
            working.current = true;
            setBusy(true);
            setError("");
            try {
              await api(
                `/github/tasks/${task.id}/links`,
                post({
                  repository_link_id: repo,
                  kind,
                  number: Number(number),
                  expected_task_version: task.version,
                }),
              );
              await load();
              setNumber("");
            } catch (e) {
              setError((e as Error).message);
            } finally {
              working.current = false;
              setBusy(false);
            }
          }}
        >
          <label>
            Repository
            <select
              required
              disabled={busy}
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
            >
              <option value="">Choose repository</option>
              {repos.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.full_name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Link type
            <select
              disabled={busy}
              value={kind}
              onChange={(e) => setKind(e.target.value)}
            >
              <option value="issue">Issue</option>
              <option value="pr">Pull request</option>
            </select>
          </label>
          <label>
            GitHub number
            <input
              disabled={busy}
              required
              type="number"
              min={1}
              value={number}
              onChange={(e) => setNumber(e.target.value)}
            />
          </label>
          <button disabled={busy}>Link to this task</button>
        </form>
      )}
    </section>
  );
}

export function GitHubNotifications({
  onOpen,
}: {
  onOpen: (kind: string, id: string) => void;
}) {
  const [items, setItems] = useState<
      {
        id: string;
        read: boolean;
        kind: string;
        title: string;
        project_id: string;
        repository: string;
      }[]
    >([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    setBusy(true);
    setError("");
    try {
      setItems(await api<typeof items>("/github/notifications"));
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
    <details className="panel mention-inbox">
      <summary>
        GitHub notifications{" "}
        {items.some((i) => !i.read)
          ? `(${items.filter((i) => !i.read).length} unread)`
          : ""}
      </summary>
      <button className="text-btn" disabled={busy} onClick={() => void load()}>
        Refresh GitHub notifications
      </button>
      {error && <p role="alert">{error}</p>}
      {!items.length && (
        <p className="muted">No accessible GitHub notifications.</p>
      )}
      {items.map((i) => (
        <article className="comment" key={i.id}>
          <strong>{readable(i.kind)}</strong>
          <p>
            {i.repository} · {i.title}
          </p>
          <div className="github-actions">
            <button
              className="text-btn"
              onClick={() => onOpen("projects", i.project_id)}
            >
              Open project
            </button>
            {!i.read && (
              <button
                className="text-btn"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await api(`/github/notifications/${i.id}/read`, post());
                    await load();
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Mark as read
              </button>
            )}
          </div>
        </article>
      ))}
    </details>
  );
}

export function GitHubProposalDelivery({
  result,
}: {
  result: unknown[] | null;
}) {
  const [receipts, setReceipts] = useState<
      {
        id: string;
        state: string;
        result?: { number?: number; error?: string };
      }[]
    >([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    setReceipts(
      (result || []).filter(
        (r): r is { id: string; kind: string; state: string } =>
          typeof r === "object" &&
          r !== null &&
          "kind" in r &&
          r.kind === "github_issue" &&
          "id" in r &&
          typeof r.id === "string" &&
          "state" in r &&
          typeof r.state === "string",
      ),
    );
  }, [result]);
  if (!receipts.length) return null;
  return (
    <section className="github-section">
      <h3>GitHub delivery</h3>
      <p>
        Approval and GitHub delivery are separate. Reload the receipt to check
        the current result.
      </p>
      {error && <p role="alert">{error}</p>}
      {receipts.map((r) => (
        <p role="status" key={r.id}>
          {readable(r.state)}
          {r.result?.number ? ` · Issue #${r.result.number}` : ""}
          {r.result?.error ? ` · ${readable(r.result.error)}` : ""}
        </p>
      ))}
      <button
        className="secondary"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            setReceipts(
              await Promise.all(
                receipts.map((r) => api<typeof r>(`/github/commands/${r.id}`)),
              ),
            );
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        Refresh GitHub delivery
      </button>
    </section>
  );
}

import Disclosure from "./Disclosure";

export type Pull = {
  number: number;
  title: string;
  state: string;
  merged: boolean;
  requested_reviewers?: { id: string; login: string }[];
  requested_teams?: string[];
  review_status: string;
  merge_status: string;
  commit_status?: string;
  checks?: { name: string; status: string; conclusion: string | null }[];
};
const readable = (value: string) => value.replaceAll("_", " ");

export default function GitHubPullRequests({
  repository,
  pulls = [],
  synchronized,
  busy,
  onRefresh,
}: {
  repository: string;
  pulls?: Pull[];
  synchronized: boolean;
  busy: boolean;
  onRefresh: (number: number) => void;
}) {
  // A PR can change state between GitHub list calls. Count each number once.
  const unique = [...new Map(pulls.map((p) => [p.number, p])).values()];
  const open = unique.filter((p) => p.state === "open" && !p.merged);
  const closed = unique.filter((p) => p.state === "closed" || p.merged);
  function item(p: Pull, historical = false) {
    const state = p.merged ? "Merged" : historical ? "Closed" : "Open";
    const checks = historical
      ? p.checks?.filter((c) => c.conclusion)
      : p.checks;
    return (
      <article
        key={p.number}
        className="github-item github-pull"
        aria-label={`Pull request #${p.number}: ${p.title}`}
      >
        <div className="github-pull-heading">
          <a
            className="github-record-link"
            href={`https://github.com/${repository}/pull/${p.number}`}
            target="_blank"
            rel="noreferrer"
          >
            #{p.number} {p.title}
          </a>
          <span
            className={`badge ${p.merged ? "completed" : historical ? "paused" : "active"}`}
          >
            {state}
          </span>
        </div>
        {historical ? (
          <p className="muted">
            {p.review_status === "pending"
              ? "No active review decision recorded."
              : p.review_status === "not_loaded"
                ? "Review history not loaded."
                : `Last review: ${readable(p.review_status)}.`}
          </p>
        ) : (
          <>
            <p>
              Review:{" "}
              {p.review_status === "pending"
                ? "awaiting review"
                : p.review_status === "not_loaded"
                  ? "not loaded"
                  : readable(p.review_status)}{" "}
              · Merge:{" "}
              {p.merge_status === "unknown"
                ? "not reported"
                : readable(p.merge_status)}
            </p>
            <p>
              Requested reviewers:{" "}
              {p.requested_reviewers?.map((r) => r.login).join(", ") || "None"}
              {p.requested_teams?.length
                ? ` · Teams: ${p.requested_teams.join(", ")}`
                : ""}
            </p>
          </>
        )}
        {!!checks?.length && (
          <div className="github-pull-checks">
            {historical && <h5>Recorded check results</h5>}
            <ul>
              {checks.map((c, i) => (
                <li key={i}>
                  {c.name}: {readable(c.conclusion || c.status)}
                </li>
              ))}
            </ul>
          </div>
        )}
        {p.commit_status && (!historical || p.commit_status !== "pending") && (
          <p>
            {historical ? "Recorded commit status" : "Commit status"}:{" "}
            {readable(p.commit_status)}
          </p>
        )}
        <button
          className="text-btn"
          disabled={busy}
          onClick={() => onRefresh(p.number)}
        >
          Load {historical ? "recorded" : "current"} reviews and checks for #
          {p.number}
        </button>
      </article>
    );
  }
  return (
    <section className="github-pulls" aria-label="Pull requests">
      <div className="section-heading">
        <h4>Open pull requests</h4>
        {(synchronized || unique.length > 0) && (
          <span
            className="badge"
            aria-label={`${open.length} open pull requests in this snapshot`}
          >
            {open.length}
          </span>
        )}
      </div>
      {!synchronized && !unique.length ? (
        <p className="muted">
          Pull requests will appear after the first synchronization.
        </p>
      ) : !open.length ? (
        <p className="inline-empty">
          No open pull requests in the latest snapshot.
        </p>
      ) : (
        open.map((p) => item(p))
      )}
      {closed.length > 0 && (
        <Disclosure
          title={
            <>
              Recently closed / merged{" "}
              <span className="badge">{closed.length}</span>
            </>
          }
        >
          <p className="muted">
            Recent synchronized pull requests. This is not the repository’s
            complete history.
          </p>
          {closed.map((p) => item(p, true))}
        </Disclosure>
      )}
    </section>
  );
}

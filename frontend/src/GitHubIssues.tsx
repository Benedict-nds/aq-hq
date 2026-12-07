import Disclosure from "./Disclosure";

export type Issue = { number: number; title: string; state: string };

export default function GitHubIssues({
  repository,
  issues = [],
  synchronized,
}: {
  repository: string;
  issues?: Issue[];
  synchronized: boolean;
}) {
  const unique = [...new Map(issues.map((issue) => [issue.number, issue])).values()];
  const open = unique.filter((issue) => issue.state === "open");
  const closed = unique.filter((issue) => issue.state === "closed");
  function item(issue: Issue) {
    return (
      <article className="github-item" key={issue.number}>
        <div className="github-pull-heading">
          <a className="github-record-link"
            href={`https://github.com/${repository}/issues/${issue.number}`}
            target="_blank" rel="noreferrer">
            #{issue.number} {issue.title}
          </a>
          <span className={`badge ${issue.state === "open" ? "active" : "paused"}`}>
            {issue.state === "open" ? "Open" : "Closed"}
          </span>
        </div>
      </article>
    );
  }
  return (
    <section className="github-pulls" aria-label="Issues">
      <div className="section-heading">
        <h4>Open issues</h4>
        {(synchronized || unique.length > 0) && (
          <span className="badge" aria-label={`${open.length} open issues in this snapshot`}>{open.length}</span>
        )}
      </div>
      {!synchronized && !unique.length ? (
        <p className="muted">Issues will appear after the first synchronization.</p>
      ) : !open.length ? (
        <p className="inline-empty">No open issues in the latest snapshot.</p>
      ) : open.map(item)}
      {closed.length > 0 && (
        <Disclosure title={<>Recently closed <span className="badge">{closed.length}</span></>}>
          <p className="muted">Recent synchronized issues. This is not the repository’s complete history.</p>
          {closed.map(item)}
        </Disclosure>
      )}
    </section>
  );
}

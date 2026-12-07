// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import GitHubPullRequests, { type Pull } from "./GitHubPullRequests";
afterEach(cleanup);
const base: Pull = {
  number: 81,
  title: "Merged delivery",
  state: "closed",
  merged: true,
  review_status: "pending",
  merge_status: "unknown",
  commit_status: "pending",
  requested_reviewers: [{ id: "1", login: "old-reviewer" }],
  checks: [
    { name: "Completed CI", status: "completed", conclusion: "success" },
    { name: "Old pending check", status: "queued", conclusion: null },
  ],
};
const props = {
  repository: "synthetic/private",
  synchronized: true,
  busy: false,
  onRefresh: vi.fn(),
};
test("zero open PRs and merged history are clearly separated", async () => {
  render(
    <GitHubPullRequests
      {...props}
      pulls={[
        base,
        { ...base, number: 82, title: "Closed without merge", merged: false },
      ]}
    />,
  );
  expect(
    screen.getByText("No open pull requests in the latest snapshot."),
  ).toBeVisible();
  expect(
    screen.getByLabelText("0 open pull requests in this snapshot"),
  ).toBeVisible();
  expect(
    screen.getByRole("article", { name: /Pull request #81/ }),
  ).not.toBeVisible();
  await userEvent.click(screen.getByText("Recently closed / merged"));
  const merged = screen.getByRole("article", { name: /Pull request #81/ });
  expect(within(merged).getByText("Merged", { exact: true })).toBeVisible();
  expect(
    within(merged).queryByText(
      /Review: pending|Merge: unknown|Requested reviewers|Commit status: pending|Old pending check/,
    ),
  ).toBeNull();
  expect(within(merged).getByText("Completed CI: success")).toBeVisible();
  expect(
    within(screen.getByRole("article", { name: /Pull request #82/ })).getByText(
      "Closed",
      { exact: true },
    ),
  ).toBeVisible();
  expect(
    screen.getByText(/not the repository’s complete history/),
  ).toBeVisible();
});
test("open PRs retain live review requests, merge status and pending checks", () => {
  const onRefresh = vi.fn();
  render(
    <GitHubPullRequests
      {...props}
      onRefresh={onRefresh}
      pulls={[
        {
          ...base,
          state: "open",
          merged: false,
          title: "Open delivery",
          review_status: "changes_requested",
          merge_status: "blocked",
        },
      ]}
    />,
  );
  const article = screen.getByRole("article", { name: /Pull request #81/ });
  expect(within(article).getByText("Open", { exact: true })).toBeVisible();
  expect(
    within(article).getByText("Review: changes requested · Merge: blocked"),
  ).toBeVisible();
  expect(
    within(article).getByText("Requested reviewers: old-reviewer"),
  ).toBeVisible();
  expect(within(article).getByText("Old pending check: queued")).toBeVisible();
  expect(screen.queryByText("Recently closed / merged")).toBeNull();
});
test("an explicit historical refresh requests details once without changing GitHub", async () => {
  const refresh = vi.fn();
  render(<GitHubPullRequests {...props} onRefresh={refresh} pulls={[base]} />);
  await userEvent.click(screen.getByText("Recently closed / merged"));
  await userEvent.click(
    screen.getByRole("button", {
      name: "Load recorded reviews and checks for #81",
    }),
  );
  expect(refresh).toHaveBeenCalledExactlyOnceWith(81);
  expect(
    screen.getByRole("link", { name: "#81 Merged delivery" }),
  ).toHaveAttribute("href", "https://github.com/synthetic/private/pull/81");
});
test("refresh reclassifies a newly merged PR and duplicate numbers do not inflate counts", () => {
  const open = { ...base, state: "open", merged: false };
  const { rerender } = render(<GitHubPullRequests {...props} pulls={[open]} />);
  expect(
    screen.getByLabelText("1 open pull requests in this snapshot"),
  ).toBeVisible();
  rerender(<GitHubPullRequests {...props} pulls={[base, base]} />);
  expect(
    screen.getByLabelText("0 open pull requests in this snapshot"),
  ).toBeVisible();
  expect(
    screen.getByRole("article", { name: /Pull request #81/ }),
  ).not.toBeVisible();
  expect(
    screen.getByText("Recently closed / merged").parentElement,
  ).toHaveTextContent("1");
});
test("an unsynchronized repository does not claim it has zero open PRs", () => {
  render(<GitHubPullRequests {...props} synchronized={false} pulls={[]} />);
  expect(screen.getByText(/first synchronization/)).toBeVisible();
  expect(
    screen.queryByLabelText("0 open pull requests in this snapshot"),
  ).toBeNull();
  expect(
    screen.queryByText("No open pull requests in the latest snapshot."),
  ).toBeNull();
});

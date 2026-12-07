// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import GitHubIssues from "./GitHubIssues";
afterEach(cleanup);
test("open issues remain visible and closed issues expand on demand", async () => {
  const user = userEvent.setup();
  render(<GitHubIssues repository="synthetic/private" synchronized issues={[
    { number: 1, title: "Current work", state: "open" },
    { number: 2, title: "Finished work", state: "closed" },
    { number: 2, title: "Finished work", state: "closed" },
  ]} />);
  expect(screen.getByRole("link", { name: "#1 Current work" })).toBeVisible();
  expect(screen.getByLabelText("1 open issues in this snapshot")).toHaveTextContent("1");
  const closed = screen.getByText("Recently closed").closest("summary")!;
  expect(closed.parentElement).not.toHaveAttribute("open");
  await user.click(closed);
  expect(closed.parentElement).toHaveAttribute("open");
  expect(screen.getAllByRole("link", { name: "#2 Finished work" })).toHaveLength(1);
  expect(screen.getByRole("link", { name: "#2 Finished work" })).toHaveAttribute("href", "https://github.com/synthetic/private/issues/2");
});
test("closed-only snapshots show an explicit open empty state", () => {
  render(<GitHubIssues repository="synthetic/private" synchronized issues={[{ number: 2, title: "Closed", state: "closed" }]} />);
  expect(screen.getByText("No open issues in the latest snapshot.")).toBeVisible();
});
test("unsynchronized repositories do not imply zero open issues", () => {
  render(<GitHubIssues repository="synthetic/private" synchronized={false} />);
  expect(screen.getByText("Issues will appear after the first synchronization.")).toBeVisible();
  expect(screen.queryByLabelText("0 open issues in this snapshot")).not.toBeInTheDocument();
  expect(screen.queryByText("Recently closed")).not.toBeInTheDocument();
});

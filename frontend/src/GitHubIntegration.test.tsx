// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, test, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  fireEvent,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  GitHubProject,
  GitHubSettings,
  GitHubTask,
  GitHubNotifications,
} from "./GitHubIntegration";
import type { Row } from "./api";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const task: Row = {
  id: "t",
  kind: "tasks",
  version: 3,
  data: { project_id: "p", title: "AQ task" },
  created_at: "",
  updated_at: "",
};
const repo = {
  id: "r",
  full_name: "synthetic/private",
  version: 2,
  synced_at: null,
  error: null,
  data: {
    pulls: [
      {
        number: 1,
        title: "<img src=x onerror=alert(1)>",
        state: "open",
        requested_reviewers: [{ id: "1", login: "reviewer" }],
        review_status: "changes_requested",
        merge_status: "blocked",
        merged: false,
        checks: [{ name: "CI", status: "completed", conclusion: "failure" }],
      },
    ],
    issues: [],
    workflows: [
      { id: 1, name: "Build", status: "completed", conclusion: "failure" },
    ],
  },
};
test("identity is reviewed explicitly before linking", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.endsWith("/pending"))
        return Response.json([
          {
            id: "flow",
            github_id: "123",
            login: "verified",
            aq_user_id: "aq-user",
          },
        ]);
      if (url.endsWith("/confirm")) return Response.json({ github_id: "123" });
      return Response.json({
        configured: true,
        owner: true,
        identity: null,
        callback_url: "https://aq.example/api/github/oauth/callback",
        webhook_url: "https://aq.example/api/github/webhook",
      });
    }),
  );
  render(<GitHubSettings />);
  await screen.findByText("verified", { exact: true });
  expect(screen.getByText("123", { exact: true })).toBeVisible();
  expect(screen.getByText("aq-user", { exact: true })).toBeVisible();
  expect(
    screen.getByRole("region", { name: "Confirm verified GitHub identity" }),
  ).toBeVisible();
  expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
  await userEvent.click(
    screen.getByRole("button", { name: "Confirm this identity link" }),
  );
  await waitFor(() =>
    expect(
      calls.some(
        (c) =>
          c.url.endsWith("/confirm") &&
          c.init?.body === JSON.stringify({ flow_id: "flow" }),
      ),
    ).toBe(true),
  );
});
test("viewer sees states safely without issue or repository controls", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json([repo])),
  );
  const { container } = render(
    <GitHubProject
      projectId="p"
      tasks={[task]}
      owner={false}
      canWrite={false}
    />,
  );
  await screen.findByText("synthetic/private");
  expect(screen.getByText(/<img src=x/)).toBeVisible();
  expect(container.querySelector("img")).toBeNull();
  expect(screen.getByText(/Review: changes requested/)).toBeVisible();
  expect(screen.getByText("CI: failure")).toBeVisible();
  expect(screen.queryByText("Create GitHub issue")).toBeNull();
  expect(screen.queryByText("Link a selected repository")).toBeNull();
});
test("issue submission includes destination and prevents duplicate submissions", async () => {
  const writes: any[] = [];
  let finish!: (r: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        writes.push(JSON.parse(String(init.body)));
        return await new Promise<Response>((r) => {
          finish = r;
        });
      }
      return Response.json(
        url.endsWith("assignees") ? [{ id: "1", login: "eligible" }] : [repo],
      );
    }),
  );
  render(<GitHubProject projectId="p" tasks={[task]} owner={false} canWrite />);
  await screen.findByText("Create GitHub issue");
  fireEvent.click(screen.getByText("Create GitHub issue"));
  fireEvent.change(screen.getByLabelText("Destination repository"), {
    target: { value: "r" },
  });
  await screen.findByRole("option", { name: "eligible" });
  fireEvent.change(screen.getByLabelText("AQ task"), {
    target: { value: "t" },
  });
  fireEvent.change(screen.getByLabelText("Issue title"), {
    target: { value: "Issue title" },
  });
  const form = screen
    .getByRole("button", { name: "Create issue" })
    .closest("form")!;
  fireEvent.submit(form);
  fireEvent.submit(form);
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({
    repository_link_id: "r",
    expected_repository_version: 2,
    task_id: "t",
    expected_task_version: 3,
    title: "Issue title",
    request_key: expect.any(String),
  });
  finish(Response.json({ id: "command", state: "queued" }));
  await screen.findByText("Issue request: queued");
  expect(
    screen.getByRole("button", { name: "Check delivery status" }),
  ).toBeEnabled();
});
test("task link errors remain readable", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? Response.json({ detail: "Task changed; refresh" }, { status: 409 })
        : Response.json(url.endsWith("/tasks/t") ? [] : [repo]),
    ),
  );
  render(<GitHubTask task={task} canWrite />);
  await screen.findByRole("option", { name: "synthetic/private" });
  fireEvent.change(screen.getByLabelText("Repository"), {
    target: { value: "r" },
  });
  fireEvent.change(screen.getByLabelText("GitHub number"), {
    target: { value: "12" },
  });
  fireEvent.submit(
    screen.getByRole("button", { name: "Link to this task" }).closest("form")!,
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Task changed; refresh",
  );
});
test("notifications open the AQ project", async () => {
  const open = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json([
        {
          id: "n",
          read: false,
          kind: "review_requested",
          title: "Private title",
          repository: "synthetic/private",
          project_id: "p",
        },
      ]),
    ),
  );
  render(<GitHubNotifications onOpen={open} />);
  await screen.findByText("synthetic/private · Private title");
  fireEvent.click(screen.getByText(/^GitHub notifications/));
  await userEvent.click(screen.getByRole("button", { name: "Open project" }));
  expect(open).toHaveBeenCalledWith("projects", "p");
});

test("repository linking requires explicit selection and final confirmation", async () => {
  const writes: { url: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        writes.push({ url, body: JSON.parse(String(init.body)) });
        return Response.json(repo);
      }
      if (url === "/api/github/installations")
        return Response.json([
          { id: "5", account: "synthetic", repository_selection: "selected" },
        ]);
      if (url === "/api/github/installations/5/repositories")
        return Response.json([{ id: "9", full_name: "synthetic/private" }]);
      return Response.json([]);
    }),
  );
  render(<GitHubProject projectId="p" tasks={[task]} owner canWrite />);
  await screen.findByText("No repositories to show");
  const user = userEvent.setup();
  await user.click(screen.getByText("Link a selected repository"));
  const confirm = screen.getByRole("button", {
    name: "Link repository to this project",
  });
  expect(confirm).toBeDisabled();
  await user.click(
    screen.getByRole("button", { name: "Load my App installations" }),
  );
  await user.selectOptions(screen.getByLabelText("Installation"), "5");
  await user.click(
    screen.getByRole("button", { name: "Load selected repositories" }),
  );
  await user.selectOptions(screen.getByLabelText("Repository"), "9");
  expect(writes).toHaveLength(0);
  expect(screen.getByText(/Linking starts synchronization/)).toBeVisible();
  await user.click(confirm);
  await waitFor(() =>
    expect(writes).toEqual([
      {
        url: "/api/github/projects/p/repositories",
        body: { installation_id: "5", repository_id: "9" },
      },
    ]),
  );
});

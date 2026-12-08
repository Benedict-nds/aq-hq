// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  cleanup,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";

const project = {
  id: "p1",
  kind: "projects",
  version: 1,
  data: {
    name: "AQ pilot",
    description: "First delivery",
    status: "active",
    category: "internal",
    priority: "high",
    target_date: null,
    success_criteria: "",
  },
};
let writes: { path: string; body: any }[] = [];
let proposals: any[] = [];
let costs: any[] = [];
let tasks: any[] = [];
let role = "owner";
beforeEach(() => {
  sessionStorage.setItem("aq-token", "synthetic-test-session");
  location.hash = "overview";
  writes = [];
  proposals = [];
  costs = [];
  tasks = [];
  role = "owner";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input).replace("/api", "");
      if (init?.method === "POST" || init?.method === "PUT") {
        writes.push({
          path,
          body: init.body ? JSON.parse(String(init.body)) : null,
        });
        return Response.json({});
      }
      let value: any = [];
      if (path === "/auth/me")
        value = { role, identity: "owner@example.com", user_id: "u1" };
      if (path === "/records/projects") value = [project];
      if (path === "/records/costing") value = costs;
      if (path === "/records/tasks") value = tasks;
      if (path.endsWith("/comments")) value = { items: [], next_cursor: null };
      if (path === "/proposals") value = proposals;
      if (path === "/workload")
        value = { week_start: "2026-11-23", members: [] };
      return Response.json(value);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("loads real project data and opens a validated project form", async () => {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "New project" }));
  const dialog = screen.getByRole("dialog", { name: "New project" });
  await user.type(within(dialog).getByLabelText("Name"), "New client project");
  await user.type(
    within(dialog).getByLabelText("Project brief"),
    "Scope this delivery",
  );
  await user.click(
    within(dialog).getByRole("button", { name: "Save project" }),
  );
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].body.name).toBe("New client project");
  expect(writes[0].path).toBe("/records/projects");
});

test("technical scope editor saves architecture and acceptance criteria", async () => {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(
    screen.getByRole("button", { name: "Scopes & requirements" }),
  );
  await user.click(screen.getByRole("button", { name: "New scope" }));
  const dialog = screen.getByRole("dialog", { name: "New scope" });
  await user.type(within(dialog).getByLabelText("Name"), "Technical MVP");
  await user.type(
    within(dialog).getByLabelText("Architecture"),
    "Shared FastAPI services",
  );
  await user.type(
    within(dialog).getByLabelText("Acceptance criteria"),
    "Proposal approval is atomic",
  );
  await user.click(within(dialog).getByRole("button", { name: "Save scope" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].body).toMatchObject({
    project_id: "p1",
    scope_type: "technical",
    architecture: "Shared FastAPI services",
    acceptance_criteria: "Proposal approval is atomic",
  });
});

test("cost sheet edits preserve concurrency version and strip derived totals", async () => {
  costs = [
    {
      id: "c1",
      kind: "costing",
      version: 3,
      data: {
        project_id: "p1",
        title: "MVP estimate",
        currency: "GHS",
        lines: [
          {
            label: "Engineering",
            category: "labour",
            quantity: "10",
            unit_cost: "100",
          },
        ],
        contingency_percent: "10",
        markup_percent: "20",
        notes: "Estimated",
        totals: { estimated_cost: "1100", proposed_price: "1320" },
      },
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "Cost sheets" }));
  await user.click(screen.getByRole("button", { name: "MVP estimate" }));
  await user.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "Edit",
    }),
  );
  const dialog = screen.getByRole("dialog", { name: "Edit cost sheet" });
  await user.click(
    within(dialog).getByRole("button", { name: "Save cost sheet" }),
  );
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].body.expected_version).toBe(3);
  expect(writes[0].body.data).not.toHaveProperty("totals");
  expect(writes[0].body.data.lines[0].unit_cost).toBe("100");
});

test("agent proposal exposes current and proposed values before owner approval", async () => {
  proposals = [
    {
      id: "proposal1",
      explanation: "Rename the AQ pilot project",
      status: "pending",
      created_at: "2026-11-23T12:00:00Z",
      operations: [
        {
          kind: "projects",
          action: "update",
          record_id: "p1",
          expected_version: 1,
          data: { ...project.data, name: "AQ delivery" },
        },
      ],
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: /Agent approvals/ }));
  await user.click(
    screen.getByRole("button", { name: /Rename the AQ pilot project/ }),
  );
  const dialog = screen.getByRole("dialog", { name: "Review agent proposal" });
  expect(
    within(dialog).getByRole("heading", { name: "Current" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", { name: "Proposed" }),
  ).toBeVisible();
  expect(writes).toHaveLength(0);
  await user.click(
    within(dialog).getByRole("button", { name: "Approve & apply" }),
  );
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].path).toBe("/proposals/proposal1/approved");
});

test("sign out revokes the server session before clearing local credentials", async () => {
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "Sign out" }));
  await waitFor(() => expect(sessionStorage.getItem("aq-token")).toBeNull());
  expect(writes).toContainEqual({ path: "/auth/logout", body: null });
});

test("comment deletion review shows current content and retains explicit owner approval", async () => {
  proposals = [
    {
      id: "comment-proposal",
      explanation: "Remove the outdated agent comment",
      status: "pending",
      created_at: "2026-11-24T12:00:00Z",
      comment_context: {
        c1: {
          id: "c1",
          author: "AQ Agent",
          content: "Old agent note",
          version: 2,
        },
      },
      operations: [
        {
          kind: "comments",
          action: "delete",
          record_id: "c1",
          expected_version: 2,
          data: { record_kind: "projects", record_id: "p1" },
        },
      ],
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: /Agent approvals/ }));
  await user.click(
    screen.getByRole("button", { name: /Remove the outdated agent comment/ }),
  );
  const dialog = screen.getByRole("dialog", { name: "Review agent proposal" });
  expect(
    within(dialog).getByRole("heading", { name: "Delete comment" }),
  ).toBeVisible();
  expect(within(dialog).getByText(/Old agent note/)).toBeVisible();
  expect(
    within(dialog).getByText("Comment deleted; replies remain visible."),
  ).toBeVisible();
  expect(within(dialog).getByText(/Current version: 2/)).toBeVisible();
  expect(writes).toHaveLength(0);
  await user.click(
    within(dialog).getByRole("button", { name: "Approve & apply" }),
  );
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].path).toBe("/proposals/comment-proposal/approved");
});

test("task details use readable labels, values and empty dependencies", async () => {
  tasks = [
    {
      id: "task-polish",
      kind: "tasks",
      version: 1,
      data: {
        title: "Review task details",
        project_id: "p1",
        status: "todo",
        priority: "medium",
        assignee_id: null,
        estimate_hours: "4",
        dependencies: [],
      },
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "Tasks" }));
  await user.click(screen.getByRole("button", { name: "Review task details" }));
  const dialog = screen.getByRole("dialog", { name: "Review task details" });
  expect(
    within(dialog).getByRole("heading", { name: "Assignee" }),
  ).toBeVisible();
  expect(
    within(dialog).getByRole("heading", {
      name: "Estimated hours",
    }),
  ).toBeVisible();
  expect(within(dialog).getByText("Unassigned", { exact: true })).toBeVisible();
  expect(within(dialog).getByText("To do", { exact: true })).toBeVisible();
  expect(within(dialog).getByText("Medium", { exact: true })).toBeVisible();
  expect(
    within(dialog).getByText("No dependencies", { exact: true }),
  ).toBeVisible();
  expect(
    within(dialog).queryByText(
      /Plain text|Replies stay visible after deletion/,
    ),
  ).toBeNull();
});

test("viewer navigation hides administration and all task writes", async () => {
  role = "viewer";
  tasks = [
    {
      id: "readonly",
      kind: "tasks",
      version: 1,
      data: {
        title: "Read-only task",
        project_id: "p1",
        status: "todo",
        priority: "medium",
        assignee_id: null,
        estimate_hours: "0",
        dependencies: [],
      },
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  expect(screen.queryByRole("button", { name: "New project" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Team & capacity" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cost sheets" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Activity" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Tasks" }));
  await user.click(screen.getByRole("button", { name: "Read-only task" }));
  const dialog = screen.getByRole("dialog", { name: "Read-only task" });
  expect(within(dialog).queryByRole("button", { name: "Edit" })).toBeNull();
  expect(within(dialog).queryByLabelText("Your comment")).toBeNull();
});

test("task hierarchy groups and collapses children, preserves search context, and creates a linked subtask", async () => {
  const base = {
    project_id: "p1",
    status: "todo",
    priority: "medium",
    assignee_id: null,
    estimate_hours: "5",
    dependencies: [],
  };
  tasks = [
    {
      id: "parent",
      kind: "tasks",
      version: 1,
      data: { ...base, title: "Delivery parent", parent_task_id: null },
    },
    {
      id: "child",
      kind: "tasks",
      version: 1,
      data: { ...base, title: "Specific child", parent_task_id: "parent" },
    },
  ];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "Tasks" }));
  expect(
    screen.getByRole("button", { name: "Specific child" }),
  ).toBeInTheDocument();
  await user.click(
    screen.getByRole("button", { name: "Toggle subtasks for Delivery parent" }),
  );
  expect(
    screen.queryByRole("button", { name: "Specific child" }),
  ).not.toBeInTheDocument();
  const search = screen.getByRole("searchbox");
  await user.type(search, "Specific child");
  expect(
    screen.getByRole("button", { name: "Delivery parent" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Specific child" }),
  ).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Delivery parent" }));
  await user.click(screen.getByRole("button", { name: "Add subtask" }));
  const dialog = screen.getByRole("dialog", { name: "Add subtask" });
  expect(within(dialog).getByLabelText("Project")).toBeDisabled();
  await user.type(within(dialog).getByLabelText("Name"), "New subtask");
  await user.click(within(dialog).getByRole("button", { name: "Save task" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].body.parent_task_id).toBe("parent");
  expect(writes[0].body.project_id).toBe("p1");
});

test("viewer password change clears the app session and returns to sign-in with confirmation", async () => {
  role = "viewer";
  const original = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      if (String(input) === "/api/workspace/settings")
        return Response.json({
          workspace: {
            name: "AQ pilot",
            owner: "viewer@example.test",
            role: "viewer",
            agent_permissions: [],
            approval_requirement: "Owner approval",
          },
          integration: {
            status: "not_configured",
            configuration_ready: false,
            last_authenticated_request_at: null,
            last_successful_verification_at: null,
            next_step: "Set up authorization",
          },
        });
      if (String(input) === "/api/auth/password/change")
        return Response.json({
          message:
            "Your password has been changed. Sign in again with your new password.",
        });
      return original(input, init);
    }),
  );
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: "Settings" }));
  await screen.findByRole("heading", { name: "Account" });
  await user.click(screen.getByRole("button", { name: "Change password" }));
  await user.type(screen.getByLabelText("Current password"), "old password");
  await user.type(screen.getByLabelText("New password"), "abcdefgh");
  await user.type(screen.getByLabelText("Confirm new password"), "abcdefgh");
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent("Sign in again");
  expect(sessionStorage.getItem("aq-token")).toBeNull();
});

test("summary cards navigate to matching lists and allow clearing the filter", async () => {
  const user = userEvent.setup();
  render(<App />);
  const active = await screen.findByRole("button", { name: "View active projects" });
  active.focus();
  await user.keyboard("{Enter}");
  expect(location.hash).toBe("#projects");
  expect(screen.getByRole("button", { name: "Show all" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show all" }));
  expect(screen.queryByRole("button", { name: "Show all" })).not.toBeInTheDocument();
  for (const [label, destination] of [["open tasks", "tasks"], ["overdue tasks", "tasks"], ["awaiting review", "approvals"]]) {
    await user.click(screen.getByRole("button", { name: "Overview" }));
    await user.click(screen.getByRole("button", { name: `View ${label}` }));
    expect(location.hash).toBe(`#${destination}`);
    expect(screen.getByRole("button", { name: "Show all" })).toBeInTheDocument();
  }
  expect(writes).toHaveLength(0);
});

test("overdue summary excludes completed and undated work", async () => {
  tasks = [
    { id: "late", kind: "tasks", version: 1, data: { title: "Late delivery", project_id: "p1", status: "todo", due_date: "2000-01-01", priority: "medium" } },
    { id: "done", kind: "tasks", version: 1, data: { title: "Finished delivery", project_id: "p1", status: "done", due_date: "2000-01-01", priority: "medium" } },
    { id: "undated", kind: "tasks", version: 1, data: { title: "Undated delivery", project_id: "p1", status: "todo", priority: "medium" } },
  ];
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "View overdue tasks" }));
  expect(screen.getByText("Late delivery")).toBeInTheDocument();
  expect(screen.queryByText("Finished delivery")).not.toBeInTheDocument();
  expect(screen.queryByText("Undated delivery")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Show all" }));
  expect(screen.getByText("Finished delivery")).toBeInTheDocument();
  expect(screen.getByText("Undated delivery")).toBeInTheDocument();
});

test("withdrawn proposals retain a short reference and cannot be approved or rejected", async () => {
  proposals = [{ id: "withdrawn-draft", reference: "Proposal #123", version: 2,
    explanation: "Cancelled duplicate delivery draft", status: "withdrawn",
    created_at: "2026-12-08T12:00:00Z", operations: [], result: null }];
  const user = userEvent.setup();
  render(<App />);
  await screen.findByRole("heading", { name: "AQ pilot" });
  await user.click(screen.getByRole("button", { name: /Agent approvals/ }));
  await user.click(screen.getByRole("button", { name: /Cancelled duplicate delivery draft/ }));
  const dialog = screen.getByRole("dialog", { name: "Review proposal #123" });
  expect(within(dialog).getByText("Withdrawn")).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: /Approve|Reject/ })).not.toBeInTheDocument();
  expect(writes).toHaveLength(0);
});

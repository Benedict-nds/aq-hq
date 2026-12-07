// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, expect, vi } from "vitest";
import MemberAdmin from "./MemberAdmin";
import WorkspaceSettings from "./WorkspaceSettings";
import { CommentsThread } from "./CommentsThread";
import Notifications from "./Notifications";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("owner creates a real copy-link invitation without claiming email delivery", async () => {
  const user = userEvent.setup();
  const writes: any[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        writes.push(JSON.parse(String(init.body)));
        return Response.json({
          invitation_link:
            "http://localhost:5173/#invite=synthetic-one-use-token",
          email_delivery: "not_configured",
        });
      }
      return Response.json(
        url.endsWith("/records/projects")
          ? [{ id: "p1", data: { name: "Assigned project" } }]
          : [],
      );
    }),
  );
  render(<MemberAdmin />);
  await screen.findByText("No invitations yet.");
  await user.type(
    screen.getByLabelText("Invitation email"),
    "member@example.test",
  );
  await user.selectOptions(screen.getByLabelText("Invitation projects"), "p1");
  await user.click(
    screen.getByRole("button", { name: "Create invitation link" }),
  );
  expect(await screen.findByText(/No email was sent/)).toBeVisible();
  expect(screen.getByLabelText("New invitation link")).toHaveValue(
    "http://localhost:5173/#invite=synthetic-one-use-token",
  );
  expect(writes[0]).toEqual({
    email: "member@example.test",
    role: "member",
    project_ids: ["p1"],
    send_email: false,
    request_key: expect.any(String),
  });
});

test("member sees only personal connection controls and honest disabled historical evidence", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.startsWith("/api/github/"))
      return Response.json(
        url.endsWith("pending")
          ? []
          : { configured: false, owner: false, identity: null },
      );
    if (init?.method === "POST") return Response.json({ enabled: true });
    return Response.json({
      workspace: {
        name: "AQ shared",
        owner: "member@example.test",
        role: "member",
        agent_permissions: [
          "Read permitted records",
          "Submit permitted change proposals",
        ],
        approval_requirement: "Only owners approve proposals.",
      },
      integration: {
        status: "disabled",
        configuration_ready: true,
        agent_enabled: false,
        endpoint: "https://aq.example/mcp",
        setup_url: "https://chatgpt.com/",
        last_authenticated_request_at: null,
        last_successful_verification_at: "2026-11-24T12:00:00Z",
        next_step: "Agent access is disabled.",
        disconnect_note: "Remove saved connections separately in ChatGPT.",
      },
    });
  });
  vi.stubGlobal("fetch", fetcher);
  render(<WorkspaceSettings />);
  expect(await screen.findByText("Disabled", { exact: true })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Manage members" })).toBeNull();
  expect(screen.queryByRole("link", { name: "View audit history" })).toBeNull();
  expect(
    screen.getByRole("link", { name: "Open ChatGPT setup" }),
  ).toHaveAttribute("href", "https://chatgpt.com/");
  expect(screen.getByLabelText("Shared MCP endpoint")).toHaveValue(
    "https://aq.example/mcp",
  );
  await user.click(
    screen.getByRole("button", { name: "Enable my agent access" }),
  );
  await waitFor(() =>
    expect(
      fetcher.mock.calls.some(
        ([path, init]) =>
          String(path).endsWith("/integration/agent-access") &&
          JSON.parse(String(init?.body)).enabled,
      ),
    ).toBe(true),
  );
});

test("mentions select real eligible user IDs and attribute agent comments", async () => {
  const user = userEvent.setup();
  const posted: any[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/mention-candidates"))
        return Response.json([
          { id: "viewer-id", email: "viewer@example.test" },
        ]);
      if (init?.method === "POST") {
        posted.push(JSON.parse(String(init.body)));
        return Response.json({
          id: "new",
          author: "member@example.test",
          content: posted[0].content,
          created_at: "2026-11-24T12:00:00Z",
          version: 1,
          can_edit: true,
          can_delete: true,
        });
      }
      return Response.json({
        items: [
          {
            id: "agent",
            author: "AQ Agent",
            initiating_member: "member@example.test",
            content: "Agent note",
            created_at: "2026-11-24T12:00:00Z",
            version: 1,
            can_edit: false,
            can_delete: false,
            replies: { items: [], next_cursor: null },
          },
        ],
        next_cursor: null,
      });
    }),
  );
  render(<CommentsThread recordKind="projects" recordId="p1" />);
  expect(await screen.findByText("for member@example.test")).toBeVisible();
  await user.click(
    screen.getByRole("button", { name: "Mention a project member" }),
  );
  await user.selectOptions(
    await screen.findByLabelText("Mention in comment"),
    "viewer-id",
  );
  await user.click(screen.getByRole("button", { name: "Post comment" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0].mentions).toEqual(["viewer-id"]);
  expect(posted[0].content).toContain("@viewer@example.test");
});

test("viewer can read threads without a comment composer or reply controls", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json({
        items: [
          {
            id: "c",
            author: "owner@example.test",
            content: "Read this",
            created_at: "2026-11-24T12:00:00Z",
            version: 1,
            can_edit: false,
            can_delete: false,
          },
        ],
        next_cursor: null,
      }),
    ),
  );
  render(
    <CommentsThread recordKind="projects" recordId="p1" canWrite={false} />,
  );
  expect(await screen.findByText("Read this")).toBeVisible();
  expect(screen.queryByLabelText("Your comment")).toBeNull();
  expect(screen.queryByRole("button", { name: "Reply" })).toBeNull();
});

test("mention inbox opens the permitted record and persists read state", async () => {
  const user = userEvent.setup();
  const onOpen = vi.fn();
  const writes: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        writes.push(url);
        return Response.json({ read: true });
      }
      return Response.json([
        {
          id: "n1",
          read: false,
          comment: {
            id: "c1",
            record_kind: "tasks",
            record_id: "t1",
            author: "owner@example.test",
            content: "Please review",
          },
        },
      ]);
    }),
  );
  render(<Notifications onOpen={onOpen} />);
  await screen.findByText("Please review");
  await user.click(screen.getByText(/Mention notifications/));
  await user.click(
    screen.getByRole("button", { name: "Open mentioned record" }),
  );
  expect(onOpen).toHaveBeenCalledWith("tasks", "t1");
  await user.click(screen.getByRole("button", { name: "Mark as read" }));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Mark as read" })).toBeNull(),
  );
  expect(writes[0]).toBe("/api/notifications/n1/read");
});

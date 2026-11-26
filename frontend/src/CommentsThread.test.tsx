// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import { CommentsThread, type Comment } from "./CommentsThread";
const note: Comment = {
  id: "c1",
  author: "owner@example.com",
  content: "<script>alert(1)</script><img src=x onerror=alert(1)>",
  version: 1,
  parent_id: null,
  created_at: "2026-11-24T12:00:00Z",
  edited_at: null,
  deleted_at: null,
  can_edit: true,
  can_delete: true,
  replies: { items: [], next_cursor: null },
  reply_count: 0,
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
function mount(fetcher: ReturnType<typeof vi.fn>) {
  vi.stubGlobal("fetch", fetcher);
  return render(<CommentsThread recordKind="projects" recordId="p1" />);
}
test("renders untrusted content as text and retains replies beneath tombstones", async () => {
  const reply = {
    ...note,
    id: "r1",
    parent_id: "c1",
    author: "AQ Agent",
    content: "Retained reply",
    can_edit: false,
    can_delete: false,
    edited_at: "2026-11-24T13:00:00Z",
    replies: undefined,
  };
  const view = mount(
    vi.fn(async () =>
      Response.json({
        items: [
          {
            ...note,
            deleted_at: "2026-11-24T14:00:00Z",
            content: "",
            can_edit: false,
            can_delete: false,
            replies: { items: [reply], next_cursor: null },
          },
          { ...note, id: "c2" },
        ],
        next_cursor: null,
      }),
    ),
  );
  expect(await screen.findByText(note.content)).toBeVisible();
  expect(view.container.querySelector("script,img")).toBeNull();
  expect(screen.getByText("Comment deleted")).toBeVisible();
  expect(screen.getByText("Retained reply")).toBeVisible();
  expect(screen.getByText("AQ Agent")).toBeVisible();
  expect(screen.getByText("Edited")).toBeVisible();
  expect(
    within(
      screen.getByRole("article", { name: "Comment by AQ Agent" }),
    ).queryByRole("button", { name: "Edit comment" }),
  ).toBeNull();
});
test("handles loading, empty state and posting with no supplied author", async () => {
  const user = userEvent.setup();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ items: [], next_cursor: null }))
    .mockResolvedValueOnce(
      Response.json({ ...note, content: "A real comment" }),
    );
  mount(fetcher);
  expect(screen.getByText("Loading comments…")).toBeVisible();
  expect(
    await screen.findByText("No comments yet. Start the conversation."),
  ).toBeVisible();
  await user.type(screen.getByLabelText("Your comment"), "A real comment");
  await user.click(screen.getByRole("button", { name: "Post comment" }));
  expect(await screen.findByText("A real comment")).toBeVisible();
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
    content: "A real comment",
  });
  expect(screen.getByLabelText("Your comment")).toHaveValue("");
});
test("preserves edit draft on conflict and sends the displayed version", async () => {
  const user = userEvent.setup();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ items: [note], next_cursor: null }))
    .mockResolvedValueOnce(
      Response.json(
        { detail: "Comment changed. Refresh and review its current version." },
        { status: 409 },
      ),
    );
  mount(fetcher);
  await user.click(await screen.findByRole("button", { name: "Edit comment" }));
  await user.clear(screen.getByLabelText("Edit your comment"));
  await user.type(screen.getByLabelText("Edit your comment"), "Keep my draft");
  await user.click(screen.getByRole("button", { name: "Save comment" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Comment changed");
  expect(screen.getByLabelText("Edit your comment")).toHaveValue(
    "Keep my draft",
  );
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
    content: "Keep my draft",
    expected_version: 1,
  });
});
test("paginates roots and confirms deletion without removing the thread", async () => {
  const user = userEvent.setup();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ items: [note], next_cursor: "c1" }))
    .mockResolvedValueOnce(
      Response.json({
        items: [{ ...note, id: "c2", content: "Older comment" }],
        next_cursor: null,
      }),
    )
    .mockResolvedValueOnce(
      Response.json({
        ...note,
        content: "",
        version: 2,
        deleted_at: "2026-11-24T15:00:00Z",
        can_edit: false,
        can_delete: false,
      }),
    );
  mount(fetcher);
  await user.click(
    await screen.findByRole("button", { name: "Load older comments" }),
  );
  expect(await screen.findByText("Older comment")).toBeVisible();
  expect(fetcher.mock.calls[1][0]).toContain("cursor=c1");
  await user.click(
    screen.getAllByRole("button", { name: "Delete comment" })[0],
  );
  await user.click(screen.getByRole("button", { name: "Confirm deletion" }));
  expect(await screen.findByText("Comment deleted")).toBeVisible();
  expect(fetcher.mock.calls[2][1].method).toBe("DELETE");
});

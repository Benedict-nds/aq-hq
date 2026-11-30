// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TaskHierarchy from "./TaskHierarchy";
import { leafTasks, groupedTasks } from "./taskTree";
import type { Row } from "./api";

const row = (
  id: string,
  parent: string | null = null,
  status = "todo",
): Row => ({
  id,
  kind: "tasks",
  version: 2,
  created_at: "",
  updated_at: "",
  data: {
    title: id,
    project_id: "project",
    parent_task_id: parent,
    status,
    estimate_hours: "4",
  },
});
const parent = row("Parent"),
  child = row("Child", "Parent"),
  done = row("Complete", "Parent", "done"),
  eligible = row("Eligible");
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
function mount(task = parent, owner = true) {
  const callbacks = {
    onOpen: vi.fn(),
    onAdd: vi.fn(),
    onChanged: vi.fn().mockResolvedValue(undefined),
    onDeleted: vi.fn().mockResolvedValue(undefined),
  };
  render(
    <TaskHierarchy
      task={task}
      tasks={[parent, child, done, eligible, row("Other", null)]}
      owner={owner}
      {...callbacks}
    />,
  );
  return callbacks;
}
test("progress, child navigation, add and eligible attachment preserve full data and version", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal("fetch", fetcher);
  const callbacks = mount();
  expect(screen.getByText("1 of 2 subtasks complete")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Child" }));
  expect(callbacks.onOpen).toHaveBeenCalledWith(child);
  await user.click(screen.getByRole("button", { name: "Add subtask" }));
  expect(callbacks.onAdd).toHaveBeenCalled();
  await user.selectOptions(
    screen.getByLabelText("Attach existing task"),
    "Eligible",
  );
  await user.click(screen.getByRole("button", { name: "Attach task" }));
  const body = JSON.parse(fetcher.mock.calls[0][1].body);
  expect(body).toEqual({
    expected_version: 2,
    data: { ...eligible.data, parent_task_id: "Parent" },
  });
  expect(callbacks.onChanged).toHaveBeenCalled();
  expect(
    screen.queryByRole("button", { name: "Delete task" }),
  ).not.toBeInTheDocument();
});
test("subtask shows parent context, detaches without deleting, and renders plain text", async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal("fetch", fetcher);
  const callbacks = mount(child);
  const user = userEvent.setup();
  expect(screen.getByText("Subtask of")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Parent" }));
  expect(callbacks.onOpen).toHaveBeenCalledWith(parent);
  await user.click(screen.getByRole("button", { name: "Detach from parent" }));
  expect(
    JSON.parse(fetcher.mock.calls[0][1].body).data.parent_task_id,
  ).toBeNull();
  expect(fetcher.mock.calls[0][1].method).toBe("PUT");
});
test("viewers have no hierarchy mutation controls", () => {
  mount(parent, false);
  expect(
    screen.queryByRole("button", { name: "Add subtask" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText("Attach existing task"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /Detach/ }),
  ).not.toBeInTheDocument();
});
test("failed hierarchy changes show the backend explanation and retain controls", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ detail: "Task hierarchy changed" }, { status: 409 }),
      ),
  );
  mount(child);
  await userEvent.click(
    screen.getByRole("button", { name: "Detach from parent" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Task hierarchy changed",
  );
  expect(
    screen.getByRole("button", { name: "Detach from parent" }),
  ).toBeEnabled();
});
test("collapsed groups hide children; search restores matching child and parent context; leaf rollups exclude parent", () => {
  const tasks = [parent, child, done, eligible];
  expect(
    groupedTasks(tasks, tasks, new Set([parent.id]), false).map((t) => t.id),
  ).toEqual(["Parent", "Eligible"]);
  expect(
    groupedTasks([child], tasks, new Set([parent.id]), true).map((t) => t.id),
  ).toEqual(["Parent", "Child"]);
  expect(leafTasks(tasks).map((t) => t.id)).toEqual([
    "Child",
    "Complete",
    "Eligible",
  ]);
});

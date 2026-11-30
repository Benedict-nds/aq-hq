import type { Row } from "./api";

export function leafTasks(tasks: Row[]) {
  const parents = new Set(
    tasks.map((t) => t.data.parent_task_id).filter(Boolean),
  );
  return tasks.filter((t) => !parents.has(t.id));
}

export function groupedTasks(
  matches: Row[],
  all: Row[],
  collapsed: Set<string>,
  searching: boolean,
) {
  const ids = new Set(matches.map((t) => t.id));
  const roots = new Map<string, Row>();
  for (const task of matches) {
    const parent = all.find((t) => t.id === task.data.parent_task_id);
    roots.set(parent?.id || task.id, parent || task);
  }
  return [...roots.values()].flatMap((parent) => [
    parent,
    ...all.filter(
      (t) =>
        t.data.parent_task_id === parent.id &&
        (searching ? ids.has(t.id) : !collapsed.has(parent.id)),
    ),
  ]);
}

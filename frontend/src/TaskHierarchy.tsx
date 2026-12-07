import { useState } from "react";
import { api, cleanData, type Row } from "./api";

export default function TaskHierarchy({
  task,
  tasks,
  owner,
  onOpen,
  onAdd,
  onChanged,
  onDeleted,
}: {
  task: Row;
  tasks: Row[];
  owner: boolean;
  onOpen: (row: Row) => void;
  onAdd: () => void;
  onChanged: () => Promise<void>;
  onDeleted: () => Promise<void>;
}) {
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const children = tasks.filter((t) => t.data.parent_task_id === task.id);
  const parent = tasks.find((t) => t.id === task.data.parent_task_id);
  const eligible = tasks.filter(
    (t) =>
      t.id !== task.id &&
      t.data.project_id === task.data.project_id &&
      !t.data.parent_task_id &&
      !tasks.some((c) => c.data.parent_task_id === t.id),
  );
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      setSelected("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function attach(row: Row, parentId: string | null) {
    await api(`/records/tasks/${row.id}`, {
      method: "PUT",
      body: JSON.stringify({
        expected_version: row.version,
        data: { ...cleanData(row), parent_task_id: parentId },
      }),
    });
    await onChanged();
  }
  return (
    <section className="subtasks" aria-label="Task hierarchy">
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {parent ? (
        <>
          <p className="muted">Subtask of</p>
          <button className="text-btn" onClick={() => onOpen(parent)}>
            {parent.data.title}
          </button>
          {owner && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => void run(() => attach(task, null))}
            >
              Detach from parent
            </button>
          )}
        </>
      ) : (
        <>
          <div className="section-heading">
            <h3>Subtasks</h3>
            {owner && (
              <button className="secondary" disabled={busy} onClick={onAdd}>
                Add subtask
              </button>
            )}
          </div>
          <p className="muted">
            {children.filter((t) => t.data.status === "done").length} of{" "}
            {children.length} subtasks complete
          </p>
          {children.length ? (
            <ul className="subtask-list">
              {children.map((child) => (
                <li key={child.id}>
                  <button className="text-btn" onClick={() => onOpen(child)}>
                    {child.data.title}
                  </button>
                  <span className={`badge ${child.data.status}`}>
                    {
                      (
                        {
                          todo: "To do",
                          in_progress: "In progress",
                          blocked: "Blocked",
                          done: "Done",
                        } as Record<string, string>
                      )[child.data.status]
                    }
                  </span>
                  {owner && (
                    <button
                      className="secondary"
                      disabled={busy}
                      aria-label={`Detach ${child.data.title}`}
                      onClick={() => void run(() => attach(child, null))}
                    >
                      Detach
                    </button>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p>No subtasks yet.</p>
          )}
          {owner && (
            <form
              className="attach-subtask"
              onSubmit={(e) => {
                e.preventDefault();
                const row = eligible.find((t) => t.id === selected);
                if (row) void run(() => attach(row, task.id));
              }}
            >
              <label>
                Attach existing task
                <select
                  value={selected}
                  onChange={(e) => setSelected(e.target.value)}
                  disabled={busy}
                >
                  <option value="">Select an eligible task</option>
                  {eligible.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.data.title}
                    </option>
                  ))}
                </select>
              </label>
              <button className="secondary" disabled={!selected || busy}>
                Attach task
              </button>
            </form>
          )}
          {children.some((t) => t.data.status !== "done") && (
            <p className="muted">
              Complete all subtasks before marking this task done. Parent status
              is controlled manually.
            </p>
          )}
        </>
      )}
      {owner && (
        <div className="task-delete">
          {children.length > 0 ? (
            <p className="muted">
              Detach or explicitly delete all subtasks before deleting this
              task.
            </p>
          ) : confirmDelete ? (
            <>
              <p>
                Delete this task? Its comments and audit history will be
                retained.
              </p>
              <button
                className="secondary danger"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await api(`/records/tasks/${task.id}`, {
                      method: "DELETE",
                      body: JSON.stringify({
                        expected_version: task.version,
                        data: {},
                      }),
                    });
                    await onDeleted();
                  })
                }
              >
                Confirm delete task
              </button>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => setConfirmDelete(false)}
              >
                Cancel
              </button>
            </>
          ) : (
            <button
              className="secondary danger"
              disabled={busy}
              onClick={() => setConfirmDelete(true)}
            >
              Delete task
            </button>
          )}
        </div>
      )}
    </section>
  );
}

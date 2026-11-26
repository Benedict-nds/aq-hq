import { useState, type FormEvent } from "react";
import { api, type Row } from "./api";
export default function TaskProgressEditor({
  row,
  onSaved,
  onClose,
}: {
  row: Row;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [data, setData] = useState({ ...row.data }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/records/tasks/" + row.id, {
        method: "PUT",
        body: JSON.stringify({ expected_version: row.version, data }),
      });
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={save}>
      <div className="form-grid">
        <label>
          Status
          <select
            value={data.status}
            onChange={(e) => setData({ ...data, status: e.target.value })}
          >
            {[
              ["todo", "To do"],
              ["in_progress", "In progress"],
              ["blocked", "Blocked"],
              ["done", "Done"],
            ].map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {[
          ["estimate_hours", "Estimated hours", "number"],
          ["start_date", "Start date", "date"],
          ["due_date", "Due date", "date"],
        ].map(([key, label, type]) => (
          <label key={key}>
            {label}
            <input
              type={type}
              min={type === "number" ? 0 : undefined}
              step={type === "number" ? "0.01" : undefined}
              value={data[key] ?? ""}
              onChange={(e) =>
                setData({ ...data, [key]: e.target.value || null })
              }
            />
          </label>
        ))}
        {[
          ["description", "Description"],
          ["acceptance_criteria", "Acceptance criteria"],
        ].map(([key, label]) => (
          <label className="wide" key={key}>
            {label}
            <textarea
              maxLength={20000}
              value={data[key]}
              onChange={(e) => setData({ ...data, [key]: e.target.value })}
            />
          </label>
        ))}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </div>
      <footer className="modal-footer">
        <button
          type="button"
          className="secondary"
          onClick={onClose}
          disabled={busy}
        >
          Cancel
        </button>
        <button className="primary" disabled={busy}>
          {busy ? "Saving…" : "Save task progress"}
        </button>
      </footer>
    </form>
  );
}

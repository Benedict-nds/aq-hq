import Disclosure from "./Disclosure";
import { useEffect, useState } from "react";
import { api } from "./api";
type Notice = {
  id: string;
  read: boolean;
  comment: {
    id: string;
    record_kind: string;
    record_id: string;
    author: string;
    content: string;
  };
};
export default function Notifications({
  onOpen,
}: {
  onOpen: (kind: string, id: string) => void;
}) {
  const [items, setItems] = useState<Notice[]>([]),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function refresh() {
    setBusy(true);
    setError("");
    try {
      setItems(await api<Notice[]>("/notifications"));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  return (
    <Disclosure
      className="panel mention-inbox"
      title={
        <>
          Mention notifications{" "}
          {items.filter((i) => !i.read).length > 0 &&
            `(${items.filter((i) => !i.read).length} unread)`}
        </>
      }
    >
      <button
        className="text-btn"
        disabled={busy}
        onClick={() => void refresh()}
      >
        Refresh notifications
      </button>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!items.length && <p className="inline-empty">No mentions yet.</p>}
      {items.map((i) => (
        <article key={i.id} className="comment">
          <strong>{i.comment.author}</strong>
          <p className="comment-content">{i.comment.content}</p>
          <button
            className="text-btn"
            onClick={() => onOpen(i.comment.record_kind, i.comment.record_id)}
          >
            Open mentioned record
          </button>
          {!i.read && (
            <button
              className="text-btn"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await api("/notifications/" + i.id + "/read", {
                    method: "POST",
                  });
                  setItems((old) =>
                    old.map((n) => (n.id === i.id ? { ...n, read: true } : n)),
                  );
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              Mark as read
            </button>
          )}
        </article>
      ))}
    </Disclosure>
  );
}

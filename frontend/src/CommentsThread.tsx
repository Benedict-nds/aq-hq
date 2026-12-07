import { MessageSquare, Reply, Pencil, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "./api";
export type Comment = {
  id: string;
  author: string;
  initiating_member?: string | null;
  mentions?: string[];
  content: string;
  version: number;
  parent_id: string | null;
  created_at: string;
  edited_at: string | null;
  deleted_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
  replies?: Page;
  reply_count?: number;
};
type Page = { items: Comment[]; next_cursor: string | null };
export function CommentsThread({
  recordKind,
  recordId,
  canWrite = true,
}: {
  recordKind: "projects" | "tasks";
  recordId: string;
  canWrite?: boolean;
}) {
  const base = `/records/${recordKind}/${recordId}/comments`;
  const [page, setPage] = useState<Page>({ items: [], next_cursor: null });
  const [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [draft, setDraft] = useState("");
  const [editing, setEditing] = useState<{
    comment: Comment;
    mode: "edit" | "reply" | "delete";
  } | null>(null);
  const [text, setText] = useState("");
  const [candidates, setCandidates] = useState<
    { id: string; email: string }[] | null
  >(null);
  const [rootMentions, setRootMentions] = useState<string[]>([]),
    [editMentions, setEditMentions] = useState<string[]>([]);
  async function findMentions() {
    setError("");
    try {
      setCandidates(
        await api<{ id: string; email: string }[]>(
          `/records/${recordKind}/${recordId}/mention-candidates`,
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }
  function mentionPicker(inEdit = false) {
    const selected = inEdit ? editMentions : rootMentions;
    return (
      <div className="mention-picker">
        <button
          type="button"
          className="text-btn"
          disabled={busy}
          onClick={() => void findMentions()}
        >
          Mention a project member
        </button>
        {candidates && (
          <label>
            {inEdit ? "Mention in reply or edit" : "Mention in comment"}
            <select
              value=""
              onChange={(e) => {
                const user = candidates.find((u) => u.id === e.target.value);
                if (!user) return;
                const next = Array.from(new Set([...selected, user.id]));
                if (inEdit) {
                  setEditMentions(next);
                  setText((v) => v + ` @${user.email} `);
                } else {
                  setRootMentions(next);
                  setDraft((v) => v + ` @${user.email} `);
                }
              }}
            >
              <option value="">Select a member…</option>
              {candidates.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.email}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
    );
  }
  function mentionPayload(ids: string[], content: string) {
    const filtered = candidates
      ? ids.filter((id) =>
          candidates.some(
            (c) => c.id === id && content.includes("@" + c.email),
          ),
        )
      : ids;
    return filtered.length ? { mentions: filtered } : {};
  }

  async function load(cursor?: string) {
    setLoading(true);
    setError("");
    try {
      const next = await api<Page>(
        base + (cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""),
      );
      setPage((old) =>
        cursor ? { ...next, items: [...old.items, ...next.items] } : next,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, [base]);
  function replace(items: Comment[], saved: Comment): Comment[] {
    return items.map((c) =>
      c.id === saved.id
        ? { ...c, ...saved }
        : {
            ...c,
            replies: c.replies
              ? { ...c.replies, items: replace(c.replies.items, saved) }
              : undefined,
          },
    );
  }
  async function submit() {
    if (busy || loading) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const mode = editing?.mode;
      const saved = await api<Comment>(
        base +
          (mode === "edit" || mode === "delete"
            ? `/${editing!.comment.id}`
            : ""),
        {
          method:
            mode === "delete" ? "DELETE" : mode === "edit" ? "PUT" : "POST",
          body: JSON.stringify(
            mode === "delete"
              ? { expected_version: editing!.comment.version }
              : mode === "edit"
                ? {
                    content: text,
                    expected_version: editing!.comment.version,
                    ...mentionPayload(editMentions, text),
                  }
                : {
                    content: editing ? text : draft,
                    ...mentionPayload(
                      editing ? editMentions : rootMentions,
                      editing ? text : draft,
                    ),
                    ...(mode === "reply"
                      ? { parent_id: editing!.comment.id }
                      : {}),
                  },
          ),
        },
      );
      setPage((old) => ({
        ...old,
        items:
          mode === "edit" || mode === "delete"
            ? replace(old.items, saved)
            : mode === "reply"
              ? old.items.map((c) =>
                  c.id === editing!.comment.id
                    ? {
                        ...c,
                        reply_count: (c.reply_count || 0) + 1,
                        replies: {
                          items: [saved, ...(c.replies?.items || [])],
                          next_cursor: c.replies?.next_cursor || null,
                        },
                      }
                    : c,
                )
              : [
                  {
                    ...saved,
                    replies: { items: [], next_cursor: null },
                    reply_count: 0,
                  },
                  ...old.items,
                ],
      }));
      if (!editing) {
        setDraft("");
        setRootMentions([]);
      }
      setEditing(null);
      setText("");
      setNotice(
        mode === "delete"
          ? "Comment deleted."
          : mode === "edit"
            ? "Comment updated."
            : "Comment posted.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function replies(c: Comment) {
    setBusy(true);
    setError("");
    try {
      const next = await api<Page>(
        `${base}/${c.id}/replies?cursor=${encodeURIComponent(c.replies!.next_cursor!)}`,
      );
      setPage((old) => ({
        ...old,
        items: old.items.map((root) =>
          root.id === c.id
            ? {
                ...root,
                replies: {
                  ...next,
                  items: [...(root.replies?.items || []), ...next.items],
                },
              }
            : root,
        ),
      }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function start(comment: Comment, mode: "edit" | "reply" | "delete") {
    setEditing({ comment, mode });
    setEditMentions(mode === "edit" ? comment.mentions || [] : []);
    setText(mode === "edit" ? comment.content : "");
    setError("");
  }
  function render(c: Comment, reply = false) {
    return (
      <article
        key={c.id}
        className={`comment${reply ? " comment-reply" : ""}${c.deleted_at ? " comment-deleted" : ""}`}
        aria-label={`Comment by ${c.author}`}
      >
        <div className="comment-meta">
          <span className="comment-avatar" aria-hidden="true">
            {c.author === "AQ Agent" ? (
              <MessageSquare size={16} />
            ) : (
              c.author.slice(0, 1).toUpperCase()
            )}
          </span>
          <div className="comment-identity">
            <strong>{c.author}</strong>
            <div className="comment-timestamps">
              {c.initiating_member && <span>for {c.initiating_member}</span>}
              <time dateTime={c.created_at}>
                {new Date(c.created_at).toLocaleString(undefined, {
                  dateStyle: "medium",
                  timeStyle: "short",
                })}
              </time>
              {c.edited_at && <span className="comment-edited">Edited</span>}
            </div>
          </div>
        </div>
        <p className="comment-content">
          {c.deleted_at ? (
            <>
              <Trash2 size={14} aria-hidden="true" />
              Comment deleted
            </>
          ) : (
            c.content
          )}
        </p>
        <div className="comment-actions">
          {canWrite && !reply && (
            <button
              className="text-btn"
              disabled={busy || loading}
              onClick={() => start(c, "reply")}
            >
              <Reply size={14} aria-hidden="true" />
              Reply
            </button>
          )}
          {canWrite && c.can_edit && (
            <button
              className="text-btn"
              disabled={busy || loading}
              onClick={() => start(c, "edit")}
            >
              <Pencil size={14} aria-hidden="true" />
              Edit comment
            </button>
          )}
          {canWrite && c.can_delete && (
            <button
              className="text-btn danger"
              disabled={busy || loading}
              onClick={() => start(c, "delete")}
            >
              <Trash2 size={14} aria-hidden="true" />
              Delete comment
            </button>
          )}
        </div>
        {editing?.comment.id === c.id && (
          <form
            className="comment-composer"
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            {editing.mode === "delete" ? (
              <p>Delete this comment? Replies will remain visible.</p>
            ) : (
              <label>
                {editing.mode === "reply" ? "Your reply" : "Edit your comment"}
                <textarea
                  autoFocus
                  maxLength={4000}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  disabled={busy || loading}
                />
              </label>
            )}
            {editing.mode !== "delete" && mentionPicker(true)}
            <div className="comment-actions">
              <button
                className="secondary"
                type="button"
                disabled={busy || loading}
                onClick={() => setEditing(null)}
              >
                Cancel
              </button>
              <button
                className="primary"
                disabled={busy || (editing.mode !== "delete" && !text.trim())}
              >
                {busy
                  ? "Saving…"
                  : editing.mode === "delete"
                    ? "Confirm deletion"
                    : "Save comment"}
              </button>
            </div>
          </form>
        )}
        {c.replies?.items.map((r) => render(r, true))}
        {c.replies?.next_cursor && (
          <button
            className="text-btn"
            disabled={busy || loading}
            onClick={() => void replies(c)}
          >
            Load older replies
          </button>
        )}
      </article>
    );
  }
  return (
    <section className="comments-thread" aria-label="Comments">
      <div className="section-heading">
        <h3>Comments</h3>
        <MessageSquare size={18} aria-hidden="true" />
      </div>
      {canWrite && (
        <form
          className="comment-composer"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <label>
            Your comment
            <textarea
              maxLength={4000}
              value={draft}
              disabled={busy || loading || !!editing}
              onChange={(e) => setDraft(e.target.value)}
            />
          </label>
          {mentionPicker()}
          <div className="comment-actions">
            <small className="muted">{draft.length}/4000</small>
            <button
              className="primary"
              disabled={busy || loading || !!editing || !draft.trim()}
            >
              {busy && !editing ? "Posting…" : "Post comment"}
            </button>
          </div>
        </form>
      )}
      {error && (
        <div role="alert" className="error">
          {error}{" "}
          <button
            className="text-btn"
            disabled={busy || loading}
            onClick={() => void load()}
          >
            Refresh comments
          </button>
        </div>
      )}
      {notice && (
        <p className="inline-notice" role="status">
          {notice}
        </p>
      )}
      {loading && <p role="status">Loading comments…</p>}
      {!loading && !error && !page.items.length && (
        <p className="inline-empty">No comments yet. Start the conversation.</p>
      )}
      {page.items.map((c) => render(c))}
      {page.next_cursor && (
        <button
          className="secondary"
          disabled={loading || busy}
          onClick={() => void load(page.next_cursor!)}
        >
          Load older comments
        </button>
      )}
    </section>
  );
}

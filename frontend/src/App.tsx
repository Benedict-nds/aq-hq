import { readableReferences } from "./references";
import {
  GitHubProject,
  GitHubTask,
  GitHubNotifications,
  GitHubProposalDelivery,
} from "./GitHubIntegration";
import Modal from "./Modal";
import TaskHierarchy from "./TaskHierarchy";
import { leafTasks, groupedTasks } from "./taskTree";
import AuthPage from "./AuthPage";
import TaskProgressEditor from "./TaskProgressEditor";
import Notifications from "./Notifications";
import { CommentsThread } from "./CommentsThread";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import {
  Activity,
  ArrowUpRight,
  Check,
  CheckCheck,
  ChevronDown,
  CircleHelp,
  ClipboardCheck,
  Clock3,
  FileText,
  FolderKanban,
  Layers3,
  LayoutDashboard,
  ListTodo,
  LogOut,
  Menu,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Users,
  Wallet,
  X,
  Map,
  Pencil,
  AlertTriangle,
  LoaderCircle,
} from "lucide-react";
import {
  api,
  cleanData,
  kinds,
  type Kind,
  type Row,
  type Proposal,
  type Data,
} from "./api";

import WorkspaceSettings from "./WorkspaceSettings";

type Store = Record<Kind, Row[]>;
type Page = "overview" | Kind | "approvals" | "activity" | "settings";
const nav = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "projects", label: "Projects", icon: FolderKanban },
  { id: "scopes", label: "Scopes & requirements", icon: FileText },
  { id: "milestones", label: "Roadmaps & milestones", icon: Map },
  { id: "tasks", label: "Tasks", icon: ListTodo },
  { id: "costing", label: "Cost sheets", icon: Wallet },
  { id: "team", label: "Team & capacity", icon: Users },
];
const names: Record<string, string> = {
  overview: "Overview",
  projects: "Projects",
  scopes: "Scopes & requirements",
  milestones: "Roadmaps & milestones",
  tasks: "Tasks",
  costing: "Cost sheets",
  team: "Team & capacity",
  approvals: "Agent approvals",
  activity: "Activity",
  settings: "Workspace settings",
};
const singular: Record<Kind, string> = {
  projects: "project",
  scopes: "scope",
  milestones: "milestone",
  tasks: "task",
  costing: "cost sheet",
  team: "team member",
};
const statusLabel = (s: string) =>
  (s === "todo" ? "to do" : s.replaceAll("_", " ")).replace(/^./, (c) =>
    c.toUpperCase(),
  );
const money = (n: string | number, c = "GHS") =>
  new Intl.NumberFormat("en-GH", {
    style: "currency",
    currency: c,
    maximumFractionDigits: 2,
  }).format(Number(n));
function localDate() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function dateLabel(d?: string) {
  return d
    ? new Date(d + "T12:00:00").toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : "Not scheduled";
}
function Badge({ value }: { value: string }) {
  return <span className={"badge " + value}>{statusLabel(value)}</span>;
}
function Empty({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: () => void;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Layers3 size={25} />
      </div>
      <h3>{title}</h3>
      <p>{body}</p>
      {action && (
        <button className="primary" onClick={action}>
          <Plus size={16} />
          Create the first one
        </button>
      )}
    </div>
  );
}
const defaults: Record<Kind, Data> = {
  projects: {
    name: "",
    description: "",
    category: "internal",
    status: "discovery",
    priority: "medium",
    target_date: null,
    success_criteria: "",
  },
  team: { name: "", role: "", skills: [], hours_per_week: "20" },
  tasks: {
    parent_task_id: null,
    project_id: "",
    title: "",
    description: "",
    status: "todo",
    priority: "medium",
    assignee_id: null,
    milestone_id: null,
    estimate_hours: "0",
    start_date: null,
    due_date: null,
    dependencies: [],
    acceptance_criteria: "",
  },
  scopes: {
    project_id: "",
    title: "",
    scope_type: "technical",
    status: "draft",
    problem: "",
    deliverables: "",
    exclusions: "",
    architecture: "",
    frontend: "",
    backend: "",
    data: "",
    integrations: "",
    ai_components: "",
    quality: "",
    deployment: "",
    acceptance_criteria: "",
    assumptions: "",
    risks: "",
  },
  costing: {
    project_id: "",
    title: "",
    currency: "GHS",
    lines: [],
    contingency_percent: "10",
    markup_percent: "0",
    notes: "",
  },
  milestones: {
    project_id: "",
    title: "",
    description: "",
    status: "planned",
    target_date: null,
    outcome: "",
  },
};
function Editor({
  kind,
  row,
  parent,
  store,
  project,
  onClose,
  onSaved,
}: {
  kind: Kind;
  row?: Row;
  parent?: Row;
  store: Store;
  project: string;
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [data, setData] = useState<Data>(() =>
    row
      ? cleanData(row)
      : {
          ...structuredClone(defaults[kind]),
          ...(parent
            ? { parent_task_id: parent.id, project_id: parent.data.project_id }
            : {}),
          ...(kind !== "team" && kind !== "projects"
            ? {
                project_id:
                  parent?.data.project_id ||
                  project ||
                  store.projects[0]?.id ||
                  "",
              }
            : {}),
        },
  );
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const set = (key: string, value: any) =>
    setData((d) => ({
      ...d,
      [key]: value,
      ...(key === "project_id" && kind === "tasks"
        ? { milestone_id: null, dependencies: [], parent_task_id: null }
        : {}),
    }));
  const field = (
    key: string,
    label: string,
    type = "text",
    required = false,
  ) => (
    <label className={type === "textarea" ? "wide" : ""} key={key}>
      {label}
      {type === "textarea" ? (
        <textarea
          rows={3}
          value={data[key] ?? ""}
          onChange={(e) => set(key, e.target.value)}
        />
      ) : (
        <input
          type={type}
          required={required}
          min={type === "number" ? 0 : undefined}
          step={type === "number" ? "0.01" : undefined}
          maxLength={type === "text" ? 180 : undefined}
          value={data[key] ?? ""}
          onChange={(e) =>
            set(
              key,
              e.target.value === "" && type === "date" ? null : e.target.value,
            )
          }
        />
      )}
    </label>
  );
  const select = (
    key: string,
    label: string,
    options: { value: string; label: string }[],
    nullable = false,
  ) => (
    <label key={key}>
      {label}
      <select
        required={!nullable}
        disabled={!!parent && key === "project_id"}
        value={data[key] ?? ""}
        onChange={(e) => set(key, e.target.value || (nullable ? null : ""))}
      >
        {nullable && <option value="">Unassigned</option>}
        {!nullable && (
          <option value="" disabled>
            Select {label.toLowerCase()}
          </option>
        )}
        {options.map((x) => (
          <option key={x.value} value={x.value}>
            {x.label}
          </option>
        ))}
      </select>
    </label>
  );
  const choices = (key: string, label: string, values: string[]) =>
    select(
      key,
      label,
      values.map((v) => ({ value: v, label: statusLabel(v) })),
    );
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api(`/records/${kind}${row ? "/" + row.id : ""}`, {
        method: row ? "PUT" : "POST",
        body: JSON.stringify(
          row ? { expected_version: row.version, data } : data,
        ),
      });
      await onSaved();
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={
        parent ? "Add subtask" : `${row ? "Edit" : "New"} ${singular[kind]}`
      }
      onClose={onClose}
    >
      <form onSubmit={save}>
        {parent && <p className="muted">Subtask of {parent.data.title}</p>}
        <div className="form-grid">
          {kind !== "projects" &&
            kind !== "team" &&
            select(
              "project_id",
              "Project",
              store.projects.map((p) => ({ value: p.id, label: p.data.name })),
            )}
          {field(
            kind === "projects" || kind === "team" ? "name" : "title",
            kind === "team" ? "Full name" : "Name",
            "text",
            true,
          )}
          {kind === "projects" && (
            <>
              {choices("category", "Project type", ["internal", "client"])}
              {choices("status", "Status", [
                "discovery",
                "planning",
                "active",
                "paused",
                "completed",
              ])}
              {choices("priority", "Priority", [
                "low",
                "medium",
                "high",
                "critical",
              ])}
              {field("target_date", "Target date", "date")}
              {field("description", "Project brief", "textarea")}
              {field("success_criteria", "Success criteria", "textarea")}
            </>
          )}
          {kind === "team" && (
            <>
              {field("role", "Role", "text", true)}
              {field(
                "hours_per_week",
                "Available hours / week",
                "number",
                true,
              )}
              <label className="wide">
                Skills (comma separated)
                <input
                  defaultValue={data.skills.join(", ")}
                  onBlur={(e) =>
                    set(
                      "skills",
                      e.target.value
                        .split(",")
                        .map((x) => x.trim())
                        .filter(Boolean),
                    )
                  }
                />
              </label>
            </>
          )}
          {kind === "tasks" && (
            <>
              {choices("status", "Status", [
                "todo",
                "in_progress",
                "blocked",
                "done",
              ])}
              {choices("priority", "Priority", [
                "low",
                "medium",
                "high",
                "critical",
              ])}
              {select(
                "assignee_id",
                "Assignee",
                store.team.map((m) => ({ value: m.id, label: m.data.name })),
                true,
              )}
              {select(
                "milestone_id",
                "Milestone",
                store.milestones
                  .filter((m) => m.data.project_id === data.project_id)
                  .map((m) => ({ value: m.id, label: m.data.title })),
                true,
              )}
              {field("estimate_hours", "Estimated hours", "number", true)}
              {field("start_date", "Start date", "date")}
              {field("due_date", "Due date", "date")}
              {field("description", "Description", "textarea")}
              {field("acceptance_criteria", "Acceptance criteria", "textarea")}
              <label className="wide">
                Dependencies
                <select
                  multiple
                  value={data.dependencies}
                  onChange={(e) =>
                    set(
                      "dependencies",
                      Array.from(e.target.selectedOptions).map((o) => o.value),
                    )
                  }
                >
                  {store.tasks
                    .filter(
                      (t) =>
                        t.data.project_id === data.project_id &&
                        t.id !== row?.id,
                    )
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.data.title}
                      </option>
                    ))}
                </select>
                <small>
                  Use Ctrl / Command to select multiple tasks. Dependencies must
                  be completed before work starts.
                </small>
              </label>
            </>
          )}
          {kind === "scopes" && (
            <>
              {choices("scope_type", "Scope type", ["technical", "product"])}
              {choices("status", "Decision status", [
                "draft",
                "review",
                "confirmed",
              ])}
              <p className="form-note wide">
                Record the scope, assumptions, and acceptance criteria.
                Technical decisions remain proposed until reviewed and
                confirmed.
              </p>
              {[
                "problem",
                "deliverables",
                "exclusions",
                ...(data.scope_type === "technical"
                  ? [
                      "architecture",
                      "frontend",
                      "backend",
                      "data",
                      "integrations",
                      "ai_components",
                      "quality",
                      "deployment",
                    ]
                  : []),
                "acceptance_criteria",
                "assumptions",
                "risks",
              ].map((k) =>
                field(
                  k,
                  k.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()),
                  "textarea",
                ),
              )}
            </>
          )}
          {kind === "milestones" && (
            <>
              {choices("status", "Status", ["planned", "active", "completed"])}
              {field("target_date", "Target date", "date")}
              {field("description", "Description", "textarea")}
              {field("outcome", "Expected outcome", "textarea")}
            </>
          )}
          {kind === "costing" && (
            <>
              {choices("currency", "Currency", ["GHS", "USD", "EUR", "GBP"])}
              {field("contingency_percent", "Contingency %", "number", true)}
              {field(
                "markup_percent",
                "Markup % on estimated cost",
                "number",
                true,
              )}
              <div className="wide cost-lines">
                <div className="section-heading">
                  <h3>Cost breakdown</h3>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      set("lines", [
                        ...data.lines,
                        {
                          label: "",
                          category: "labour",
                          quantity: "1",
                          unit_cost: "0",
                        },
                      ])
                    }
                  >
                    <Plus size={15} />
                    Add line
                  </button>
                </div>
                {data.lines.map((line: Data, i: number) => (
                  <div className="cost-line" key={i}>
                    <label>
                      Item
                      <input
                        required
                        placeholder="e.g. Backend development"
                        value={line.label}
                        onChange={(e) =>
                          set(
                            "lines",
                            data.lines.map((x: Data, j: number) =>
                              j === i ? { ...x, label: e.target.value } : x,
                            ),
                          )
                        }
                      />
                    </label>
                    <label>
                      Category
                      <select
                        value={line.category}
                        onChange={(e) =>
                          set(
                            "lines",
                            data.lines.map((x: Data, j: number) =>
                              j === i ? { ...x, category: e.target.value } : x,
                            ),
                          )
                        }
                      >
                        {["labour", "infrastructure", "service", "other"].map(
                          (c) => (
                            <option key={c}>{c}</option>
                          ),
                        )}
                      </select>
                    </label>
                    {["quantity", "unit_cost"].map((k) => (
                      <label key={k}>
                        {k === "quantity" ? "Quantity" : "Unit cost"}
                        <input
                          type="number"
                          min="0"
                          step="0.01"
                          required
                          value={line[k]}
                          onChange={(e) =>
                            set(
                              "lines",
                              data.lines.map((x: Data, j: number) =>
                                j === i ? { ...x, [k]: e.target.value } : x,
                              ),
                            )
                          }
                        />
                      </label>
                    ))}
                    <button
                      aria-label={`Remove line ${i + 1}`}
                      type="button"
                      className="icon-btn"
                      onClick={() =>
                        set(
                          "lines",
                          data.lines.filter((_: any, j: number) => j !== i),
                        )
                      }
                    >
                      <X size={16} />
                    </button>
                  </div>
                ))}
                <small>Totals update when you save. Tax is not included.</small>
              </div>
              {field("notes", "Assumptions and notes", "textarea")}
            </>
          )}
        </div>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <footer className="modal-footer">
          <button type="button" className="secondary" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} />
            ) : (
              <Check size={16} />
            )}
            Save {singular[kind]}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
export default function App() {
  const [signed, setSigned] = useState(!!sessionStorage.getItem("aq-token")),
    [page, setPage] = useState<Page>(
      (location.hash.slice(1) in names
        ? location.hash.slice(1)
        : "overview") as Page,
    ),
    [project, setProject] = useState(""),
    [search, setSearch] = useState(""),
    [store, setStore] = useState<Store>({
      projects: [],
      team: [],
      tasks: [],
      scopes: [],
      costing: [],
      milestones: [],
    }),
    [proposals, setProposals] = useState<Proposal[]>([]),
    [activity, setActivity] = useState<any[]>([]),
    [workload, setWorkload] = useState<any[]>([]),
    [week, setWeek] = useState(""),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true),
    [mobile, setMobile] = useState(false),
    [editor, setEditor] = useState<{
      kind: Kind;
      row?: Row;
      parent?: Row;
    } | null>(null),
    [detail, setDetail] = useState<Row | null>(null),
    [proposal, setProposal] = useState<Proposal | null>(null),
    [busy, setBusy] = useState(false),
    [toast, setToast] = useState("");
  const [account, setAccount] = useState<{
    role: string;
    identity: string;
    user_id: string;
  } | null>(null);
  const [collapsedTasks, setCollapsedTasks] = useState<Set<string>>(new Set());
  const isOwner = account?.role === "owner";
  const canEdit = (row: Row) =>
    isOwner || (account?.role === "member" && row.kind === "tasks");
  const [authRoute, setAuthRoute] = useState(location.hash);
  const [authNotice, setAuthNotice] = useState("");
  const refreshSequence = useRef(0);
  const menuTrigger = useRef<HTMLButtonElement>(null);
  const closeMenuButton = useRef<HTMLButtonElement>(null);
  const closeMenu = () => {
    setMobile(false);
    menuTrigger.current?.focus();
  };
  useLayoutEffect(() => {
    if (mobile) closeMenuButton.current?.focus({ preventScroll: true });
  }, [mobile]);
  const clearSession = () => {
    refreshSequence.current++;
    setAccount(null);
    setDetail(null);
    setEditor(null);
    setProposal(null);
    setStore({
      projects: [],
      tasks: [],
      scopes: [],
      costing: [],
      team: [],
      milestones: [],
    });
    setMobile(false);
    sessionStorage.removeItem("aq-token");
    setSigned(false);
  };
  const logout = async () => {
    try {
      await api("/auth/logout", { method: "POST" });
      clearSession();
    } catch (e: any) {
      setError(e.message || "Sign-out failed. Please retry.");
    }
  };
  useEffect(() => {
    window.addEventListener("aq-session-expired", clearSession);
    return () => window.removeEventListener("aq-session-expired", clearSession);
  }, []);
  useEffect(() => {
    const fn = () => {
      const v = location.hash.slice(1);
      setAuthRoute(location.hash);
      if (v in names) { setPage(v as Page); if (v === "overview") setSummaryFilter(""); }
    };
    window.addEventListener("hashchange", fn);
    return () => window.removeEventListener("hashchange", fn);
  }, []);
  async function refresh() {
    const sequence = ++refreshSequence.current;
    setError("");
    const current = await api<{
      role: string;
      identity: string;
      user_id: string;
    }>("/auth/me");
    if (sequence !== refreshSequence.current) return;
    setAccount(current);
    const owner = current.role === "owner";
    const results = await Promise.all([
      ...kinds.map((k) =>
        owner || !["team", "costing"].includes(k)
          ? api<Row[]>(`/records/${k}`)
          : Promise.resolve([]),
      ),
      api<Proposal[]>("/proposals"),
      owner ? api<any[]>("/audit") : Promise.resolve([]),
      owner
        ? api<any>("/workload")
        : Promise.resolve({ members: [], week_start: "" }),
    ]);
    if (sequence !== refreshSequence.current) return;
    const next = {} as Store;
    kinds.forEach((k, i) => (next[k] = results[i] as Row[]));
    setStore(next);
    setProposals(results[6] as Proposal[]);
    setActivity(results[7] as any[]);
    setWorkload((results[8] as any).members);
    setWeek((results[8] as any).week_start);
    if (
      !owner &&
      ["team", "costing", "activity"].includes(location.hash.slice(1))
    )
      go("overview");
  }
  useEffect(() => {
    if (signed) {
      setLoading(true);
      refresh()
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    }
  }, [signed]);
  useEffect(() => {
    if (toast) {
      const t = setTimeout(() => setToast(""), 3500);
      return () => clearTimeout(t);
    }
  }, [toast]);
  function go(p: Page) {
    if (
      account &&
      account.role !== "owner" &&
      ["team", "costing", "activity"].includes(p)
    )
      p = "overview";
    setSummaryFilter("");
    setPage(p);
    location.hash = p;
    setSearch("");
    if (mobile) closeMenu();
  }
  const [summaryFilter, setSummaryFilter] = useState("");
  const displayExplanation = (text: string) => readableReferences(text, [...Object.values(store).flat(), ...proposals]);
  const pending = proposals.filter((p) => p.status === "pending").length;
  const related = (rows: Row[]) =>
    rows.filter(
      (r) =>
        (!project || r.data.project_id === project || r.id === project) &&
        (!search ||
          JSON.stringify(r.data).toLowerCase().includes(search.toLowerCase())),
    );
  const title = (r: Row) => r.data.title || r.data.name;
  const projectName = (id: string) =>
    store.projects.find((p) => p.id === id)?.data.name || "Unknown project";
  const memberName = (id: string) =>
    store.team.find((p) => p.id === id)?.data.name || "Unassigned";
  const openTasks = related(leafTasks(store.tasks)).filter(
    (t) => t.data.status !== "done",
  );
  const overdue = openTasks.filter(
    (t) => t.data.due_date && t.data.due_date < localDate(),
  );
  const blocked = openTasks.filter((t) => t.data.status === "blocked");
  const projects = related(store.projects).filter(p => summaryFilter !== "Active projects" || p.data.status === "active");
  const visibleTasks = summaryFilter === "Open tasks" ? openTasks : summaryFilter === "Overdue tasks" ? overdue : related(store.tasks);
  const visibleProposals = summaryFilter === "Awaiting review" ? proposals.filter(p => p.status === "pending") : proposals;

  const edit = (kind: Kind, row?: Row) => {
    if (!isOwner && (!row || !canEdit(row))) return;
    setDetail(null);
    setEditor({ kind, row });
  };
  async function saved() {
    await refresh();
    setToast("Saved to your workspace");
  }
  async function decision(value: "approved" | "rejected") {
    if (!proposal) return;
    setBusy(true);
    try {
      await api(`/proposals/${proposal.id}/${value}`, { method: "POST" });
      await refresh();
      setProposal(null);
      setToast(
        value === "approved"
          ? "Changes applied and recorded"
          : "Proposal rejected",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!signed || /^#(invite=|reset=|enroll=|forgot$|sign-in$)/.test(authRoute))
    return (
      <>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <AuthPage
          route={authRoute}
          notice={authNotice}
          onPasswordChanged={clearSession}
          onLogin={() => {
            setAuthNotice("");
            setAccount(null);
            setDetail(null);
            setEditor(null);
            setProposal(null);
            setPage("overview");
            setAuthRoute("#overview");
            setSigned(true);
            setLoading(true);
            void refresh()
              .catch((e) => setError(e.message))
              .finally(() => setLoading(false));
          }}
        />
      </>
    );
  function projectCard(r: Row) {
    const tasks = leafTasks(
      store.tasks.filter((t) => t.data.project_id === r.id),
    );
    const done = tasks.filter((t) => t.data.status === "done").length;
    const progress = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
    return (
      <button
        className="project-card"
        key={r.id}
        onClick={() => {
          setProject(r.id);
          setDetail(r);
        }}
      >
        <div className="project-top">
          <span className="project-icon">
            <FolderKanban size={20} />
          </span>
          <Badge value={r.data.status} />
        </div>
        <h3>{r.data.name}</h3>
        <p>
          {r.data.description || "Add a brief to give this project direction."}
        </p>
        <div className="project-meta">
          <span>{r.data.category} project</span>
          <span>{dateLabel(r.data.target_date)}</span>
        </div>
        <div className="progress">
          <span style={{ width: progress + "%" }} />
        </div>
        <div className="project-bottom">
          <span>
            {done} / {tasks.length} tasks complete
          </span>
          <strong>{progress}%</strong>
        </div>
      </button>
    );
  }
  function taskTable(rows: Row[]) {
    return rows.length ? (
      <div
        className="table-wrap"
        tabIndex={0}
        role="region"
        aria-label="Tasks table"
      >
        <table>
          <thead>
            <tr>
              <th>Task</th>
              <th>Status</th>
              <th>Owner</th>
              <th>Priority</th>
              <th>Due date</th>
              <th>Hours</th>
            </tr>
          </thead>
          <tbody>
            {groupedTasks(rows, store.tasks, collapsedTasks, !!search || !!summaryFilter).map(
              (t) => (
                <tr
                  key={t.id}
                  className={t.data.parent_task_id ? "subtask-row" : ""}
                  onClick={() => setDetail(t)}
                >
                  <td>
                    {store.tasks.some(
                      (c) => c.data.parent_task_id === t.id,
                    ) && (
                      <button
                        className="hierarchy-toggle"
                        aria-expanded={!!search || !collapsedTasks.has(t.id)}
                        aria-label={`Toggle subtasks for ${t.data.title}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setCollapsedTasks((previous) => {
                            const next = new Set(previous);
                            if (next.has(t.id)) next.delete(t.id);
                            else next.add(t.id);
                            return next;
                          });
                        }}
                      >
                        {!search && collapsedTasks.has(t.id) ? "▸" : "▾"}
                      </button>
                    )}
                    <button
                      className="table-title"
                      onClick={() => setDetail(t)}
                    >
                      {t.data.title}
                    </button>
                    {t.reference && <small>{t.reference}</small>}
                    <small>{projectName(t.data.project_id)}</small>
                  </td>
                  <td>
                    <Badge value={t.data.status} />
                  </td>
                  <td>
                    <span className="person">
                      <span className="avatar small">
                        {memberName(t.data.assignee_id).slice(0, 1)}
                      </span>
                      {memberName(t.data.assignee_id)}
                    </span>
                  </td>
                  <td>
                    <span className={"priority " + t.data.priority}>
                      {t.data.priority}
                    </span>
                  </td>
                  <td
                    className={
                      t.data.status !== "done" &&
                      t.data.due_date &&
                      t.data.due_date < localDate()
                        ? "late"
                        : ""
                    }
                  >
                    {dateLabel(t.data.due_date)}
                    {t.data.status !== "done" &&
                      t.data.due_date &&
                      t.data.due_date < localDate() && <small>Overdue</small>}
                  </td>
                  <td>
                    {store.tasks.some((c) => c.data.parent_task_id === t.id)
                      ? `${store.tasks.filter((c) => c.data.parent_task_id === t.id).reduce((sum, c) => sum + Number(c.data.estimate_hours), 0)}h · subtasks`
                      : `${t.data.estimate_hours}h`}
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
    ) : (
      <Empty
        title="No tasks to show"
        body="Break your scope into actionable work, with an owner and a definition of done."
        action={isOwner ? () => edit("tasks") : undefined}
      />
    );
  }
  return (
    <div className="shell">
      {mobile && <div className="nav-backdrop" onClick={closeMenu} />}
      <aside
        id="workspace-navigation"
        className={mobile ? "sidebar visible" : "sidebar"}
        onKeyDown={(e) => {
          if (!mobile || !menuTrigger.current?.offsetWidth) return;
          if (e.key === "Escape") closeMenu();
          if (e.key !== "Tab") return;
          const buttons = e.currentTarget.querySelectorAll("button");
          const first = buttons[0];
          const last = buttons[buttons.length - 1];
          if (e.shiftKey && e.target === first) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && e.target === last) {
            e.preventDefault();
            first.focus();
          }
        }}
      >
        <div className="brand">
          <img className="logo" src="/aetherqore-logo.png" alt="" />
          <strong>
            AetherQore<span>WORKSPACE</span>
          </strong>
          <button
            className="icon-btn mobile-only nav-close"
            aria-label="Close navigation"
            ref={closeMenuButton}
            onClick={closeMenu}
          >
            <X size={20} />
          </button>
        </div>
        <span className="nav-label">WORKSPACE</span>
        <nav aria-label="Workspace">
          {nav
            .filter((n) => isOwner || !["team", "costing"].includes(n.id))
            .map((n) => (
              <button
                key={n.id}
                className={page === n.id ? "nav-item selected" : "nav-item"}
                aria-current={page === n.id ? "page" : undefined}
                onClick={() => go(n.id as Page)}
              >
                <n.icon size={18} />
                {n.label}
              </button>
            ))}
        </nav>
        <span className="nav-label">OPERATIONS</span>
        <nav aria-label="Operations">
          <button
            className={page === "approvals" ? "nav-item selected" : "nav-item"}
            aria-current={page === "approvals" ? "page" : undefined}
            onClick={() => go("approvals")}
          >
            <ShieldCheck size={18} />
            Agent approvals
            {pending > 0 && <span className="nav-count">{pending}</span>}
          </button>
          {isOwner && (
            <button
              className={page === "activity" ? "nav-item selected" : "nav-item"}
              aria-current={page === "activity" ? "page" : undefined}
              onClick={() => go("activity")}
            >
              <Activity size={18} />
              Activity
            </button>
          )}
          <button
            className={page === "settings" ? "nav-item selected" : "nav-item"}
            aria-current={page === "settings" ? "page" : undefined}
            onClick={() => go("settings")}
          >
            <Settings2 size={18} />
            Settings
          </button>
        </nav>
        <div className="sidebar-bottom">
          <button className="sidebar-sign-out" onClick={logout}>
            <LogOut size={18} />
            Sign out
          </button>
        </div>
      </aside>
      <main>
        <div className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-btn mobile-only"
              aria-label="Open navigation"
              aria-controls="workspace-navigation"
              aria-expanded={mobile}
              ref={menuTrigger}
              onClick={() => setMobile(true)}
            >
              <Menu size={20} />
            </button>
            <span>Workspace</span>
            <span>/</span>
            <strong>{names[page] || "Overview"}</strong>
          </div>
          <div className="top-actions">
            <span className="date-today">
              {new Date().toLocaleDateString("en-GB", {
                day: "numeric",
                month: "short",
                year: "numeric",
              })}
            </span>
            <button
              className="help-button"
              onClick={() => go("settings")}
              aria-label="Workspace setup help"
            >
              <CircleHelp size={19} />
            </button>
            <div className="top-profile">
              <span className="avatar" aria-hidden="true">
                O
              </span>
              <span>
                {account?.identity} · {account?.role}
              </span>
            </div>
          </div>
        </div>
        <div className="content">
          <header className="page-heading">
            <div>
              <h1>{names[page] || "Overview"}</h1>
              <p>
                {
                  (
                    {
                      overview:
                        "Track project progress, upcoming work, and team capacity.",
                      projects: "Manage client and internal projects.",
                      scopes:
                        "Define product requirements and technical decisions.",
                      milestones: "Track delivery milestones across projects.",
                      tasks: "Track assignments, deadlines, and dependencies.",
                      costing:
                        "Manage estimates, contingencies, and proposed prices.",
                      team: "Review weekly availability and scheduled work.",
                      approvals: "Review the changes your agent has prepared.",
                      activity:
                        "Review workspace changes and their audit details.",
                      settings:
                        "Review workspace access and integration status.",
                    } as any
                  )[page]
                }
              </p>
            </div>
            <div className="heading-actions">
              {page !== "team" && page !== "settings" && (
                <label className="project-filter">
                  <FolderKanban size={16} />
                  <select
                    aria-label="Filter by project"
                    value={project}
                    onChange={(e) => setProject(e.target.value)}
                  >
                    <option value="">All projects</option>
                    {store.projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.data.name}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </label>
              )}
              {isOwner &&
                (kinds.includes(page as Kind) || page === "overview") && (
                  <button
                    className="primary"
                    onClick={() =>
                      edit(page === "overview" ? "projects" : (page as Kind))
                    }
                  >
                    <Plus size={17} />
                    New{" "}
                    {page === "overview" ? "project" : singular[page as Kind]}
                  </button>
                )}
            </div>
          </header>
          {error && (
            <div className="error" role="alert">
              {error}
              <button
                className="text-btn"
                onClick={() => {
                  setLoading(true);
                  refresh()
                    .catch((e) => setError(e.message))
                    .finally(() => setLoading(false));
                }}
              >
                Retry
              </button>
            </div>
          )}
          {loading ? (
            <div className="loading" role="status">
              <LoaderCircle className="spin" />
              Loading your workspace…
            </div>
          ) : (
            <>
              {page === "overview" && (
                <>
                  <div className="stats">
                    {[
                      {
                        label: "Active projects",
                        destination: "projects" as Page,
                        value: projects.filter(
                          (p) => p.data.status === "active",
                        ).length,
                        sub: `${projects.length} total in workspace`,
                        icon: FolderKanban,
                      },
                      {
                        label: "Open tasks",
                        destination: "tasks" as Page,
                        value: openTasks.length,
                        sub: `${blocked.length} currently blocked`,
                        icon: ListTodo,
                      },
                      {
                        label: "Overdue tasks",
                        destination: "tasks" as Page,
                        value: overdue.length,
                        sub: "Open work past its due date",
                        icon: Clock3,
                      },
                      {
                        label: "Awaiting review",
                        destination: "approvals" as Page,
                        value: pending,
                        sub: "Proposed agent changes",
                        icon: ClipboardCheck,
                      },
                    ].map((s) => (
                      <button type="button" className="stat" key={s.label}
                        aria-label={`View ${s.label.toLowerCase()}`}
                        onClick={() => { go(s.destination); setSummaryFilter(s.label); }}>
                        <div>
                          <span>{s.label}</span>
                          <span className="stat-icon">
                            <s.icon size={17} aria-hidden="true" />
                          </span>
                        </div>
                        <strong>{s.value}</strong>
                        <small>{s.sub}</small>
                      </button>
                    ))}
                  </div>
                  <div className="overview-lower">
                    <section className="panel">
                      <div className="panel-heading">
                        <h2>Open work</h2>
                        <button
                          className="text-btn"
                          onClick={() => go("tasks")}
                        >
                          All tasks
                        </button>
                      </div>
                      {taskTable(
                        [...openTasks]
                          .sort((a, b) =>
                            (a.data.due_date || "9999").localeCompare(
                              b.data.due_date || "9999",
                            ),
                          )
                          .slice(0, 5),
                      )}
                    </section>
                    {isOwner && (
                      <section className="panel capacity-panel">
                        <div className="panel-heading">
                          <h2>Team capacity</h2>
                          <Users size={18} />
                        </div>
                        <p className="panel-sub">Week of {dateLabel(week)}</p>
                        {workload.length ? (
                          workload.map((m) => (
                            <div className="capacity" key={m.id}>
                              <div className="person">
                                <span className="avatar small">
                                  {m.name[0]}
                                </span>
                                <div>
                                  <strong>{m.name}</strong>
                                  <small>{m.role}</small>
                                </div>
                                <span className={m.over_capacity ? "late" : ""}>
                                  {m.allocated_hours} / {m.capacity_hours}h
                                </span>
                              </div>
                              <div
                                className={
                                  "progress " + (m.over_capacity ? "over" : "")
                                }
                              >
                                <span
                                  style={{
                                    width:
                                      Math.min(
                                        100,
                                        Number(m.capacity_hours)
                                          ? (Number(m.allocated_hours) /
                                              Number(m.capacity_hours)) *
                                              100
                                          : Number(m.allocated_hours)
                                            ? 100
                                            : 0,
                                      ) + "%",
                                  }}
                                />
                              </div>
                              {Number(m.unscheduled_hours) > 0 && (
                                <small>
                                  {m.unscheduled_hours}h without a complete
                                  schedule
                                </small>
                              )}
                            </div>
                          ))
                        ) : (
                          <div className="mini-empty">
                            <Users size={28} />
                            <p>
                              Add your team to plan around real availability.
                            </p>
                            <button
                              className="text-btn"
                              onClick={() => edit("team")}
                            >
                              Add a team member
                            </button>
                          </div>
                        )}
                        <p className="capacity-note">
                          Based on task estimates spread across scheduled
                          weekdays.
                        </p>
                      </section>
                    )}
                  </div>
                  <section className="overview-projects">
                    <div className="section-heading">
                      <h2>Project progress</h2>
                      <button
                        className="text-btn"
                        onClick={() => go("projects")}
                      >
                        View all projects <ArrowUpRight size={15} />
                      </button>
                    </div>
                    {projects.length ? (
                      <div className="project-grid">
                        {projects.slice(0, 3).map(projectCard)}
                      </div>
                    ) : (
                      <div className="panel">
                        <Empty
                          title="No projects to show"
                          body="Add an internal product or client project. Scope, tasks, milestones, and costs will stay connected."
                          action={isOwner ? () => edit("projects") : undefined}
                        />
                      </div>
                    )}
                  </section>
                </>
              )}
              {summaryFilter && (
                <div className="summary-filter"><span>{summaryFilter}</span>
                  <button type="button" className="text-btn" onClick={() => setSummaryFilter("")}>Show all</button>
                </div>
              )}
              {kinds.includes(page as Kind) && (
                <>
                  <div className="list-toolbar">
                    <label className="search">
                      <Search size={17} />
                      <input
                        type="search"
                        aria-label={`Search ${names[page].toLowerCase()}`}
                        placeholder={`Search ${names[page].toLowerCase()}…`}
                        value={search}
                        onChange={(e) => setSearch(e.target.value)}
                      />
                    </label>
                    <span>
                      {
                        (page === "team"
                          ? store.team.filter((r) =>
                              JSON.stringify(r.data)
                                .toLowerCase()
                                .includes(search.toLowerCase()),
                            )
                          : page === "projects" ? projects : page === "tasks" ? visibleTasks : related(store[page as Kind])
                        ).length
                      }{" "}
                      records
                    </span>
                  </div>
                  {page === "projects" &&
                    (projects.length ? (
                      <div className="project-grid">
                        {projects.map(projectCard)}
                      </div>
                    ) : (
                      <div className="panel">
                        <Empty
                          title="No projects yet"
                          body="Create a project to start connecting your scope, team, and delivery plan."
                          action={isOwner ? () => edit("projects") : undefined}
                        />
                      </div>
                    ))}
                  {page === "tasks" && (
                    <div className="panel">
                      {taskTable(visibleTasks)}
                    </div>
                  )}
                  {page === "team" && (
                    <>
                      <div className="team-grid">
                        {store.team
                          .filter((m) =>
                            JSON.stringify(m.data)
                              .toLowerCase()
                              .includes(search.toLowerCase()),
                          )
                          .map((m) => {
                            const w = workload.find((w) => w.id === m.id);
                            return (
                              <button
                                className="team-card panel"
                                key={m.id}
                                onClick={() => setDetail(m)}
                              >
                                <span className="avatar large">
                                  {m.data.name[0]}
                                </span>
                                <h3>{m.data.name}</h3>
                                <p>{m.data.role}</p>
                                <div className="skill-tags">
                                  {m.data.skills.map((s: string) => (
                                    <span key={s}>{s}</span>
                                  ))}
                                </div>
                                <div className="team-metric">
                                  <span>Weekly capacity</span>
                                  <strong>{m.data.hours_per_week}h</strong>
                                </div>
                                <div className="team-metric">
                                  <span>Scheduled this week</span>
                                  <strong
                                    className={w?.over_capacity ? "late" : ""}
                                  >
                                    {w?.allocated_hours || 0}h
                                  </strong>
                                </div>
                                <div className="team-metric">
                                  <span>Unscheduled effort</span>
                                  <strong>{w?.unscheduled_hours || 0}h</strong>
                                </div>
                              </button>
                            );
                          })}
                      </div>
                      {!store.team.length && (
                        <div className="panel">
                          <Empty
                            title="Meet the people behind the work"
                            body="Add names, roles, skills, and weekly availability to make realistic plans."
                            action={() => edit("team")}
                          />
                        </div>
                      )}
                      <p className="page-note">
                        Capacity covers all projects. Allocation assumes work is
                        spread evenly across weekdays; holidays and leave are
                        not modeled yet.
                      </p>
                    </>
                  )}
                  {(["scopes", "costing", "milestones"] as string[]).includes(
                    page,
                  ) &&
                    (related(store[page as Kind]).length ? (
                      <div className="panel">
                        <div
                          className="table-wrap"
                          tabIndex={0}
                          role="region"
                          aria-label={names[page] + " table"}
                        >
                          <table>
                            <thead>
                              <tr>
                                <th>
                                  {page === "scopes"
                                    ? "Scope"
                                    : page === "costing"
                                      ? "Cost sheet"
                                      : "Milestone"}
                                </th>
                                <th>Project</th>
                                <th>
                                  {page === "costing"
                                    ? "Estimated cost"
                                    : "Status"}
                                </th>
                                <th>
                                  {page === "costing"
                                    ? "Proposed price"
                                    : page === "scopes"
                                      ? "Type"
                                      : "Target date"}
                                </th>
                                <th>Version</th>
                              </tr>
                            </thead>
                            <tbody>
                              {related(store[page as Kind])
                                .sort((a, b) =>
                                  page === "milestones"
                                    ? (
                                        a.data.target_date || "9999"
                                      ).localeCompare(
                                        b.data.target_date || "9999",
                                      )
                                    : 0,
                                )
                                .map((r) => (
                                  <tr key={r.id} onClick={() => setDetail(r)}>
                                    <td>
                                      <button
                                        className="table-title"
                                        onClick={() => setDetail(r)}
                                      >
                                        {title(r)}
                                      </button>
                                    </td>
                                    <td>{projectName(r.data.project_id)}</td>
                                    <td>
                                      {page === "costing" ? (
                                        money(
                                          r.data.totals.estimated_cost,
                                          r.data.currency,
                                        )
                                      ) : (
                                        <Badge value={r.data.status} />
                                      )}
                                    </td>
                                    <td>
                                      {page === "costing"
                                        ? money(
                                            r.data.totals.proposed_price,
                                            r.data.currency,
                                          )
                                        : page === "scopes"
                                          ? r.data.scope_type
                                          : dateLabel(r.data.target_date)}
                                    </td>
                                    <td>v{r.version}</td>
                                  </tr>
                                ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : (
                      <div className="panel">
                        <Empty
                          title={`No ${names[page].toLowerCase()} yet`}
                          body={
                            store.projects.length
                              ? "Create a record to give this project more clarity."
                              : "Create a project first, then add its plans and requirements."
                          }
                          action={
                            isOwner ? () => edit(page as Kind) : undefined
                          }
                        />
                      </div>
                    ))}
                </>
              )}
              {page === "approvals" && (
                <>
                  {visibleProposals.length ? (
                    visibleProposals.map((p) => (
                      <button
                        className="proposal-card panel"
                        key={p.id}
                        onClick={() => {
                          setError("");
                          setProposal(p);
                        }}
                      >
                        <span className="proposal-icon">
                          <ShieldCheck size={22} />
                        </span>
                        <div>
                          {p.reference && <small>{p.reference}</small>}
                          <h3>{displayExplanation(p.explanation)}</h3>
                          <p>
                            {p.operations.length} proposed changes ·{" "}
                            {new Date(p.created_at).toLocaleString()}
                          </p>
                        </div>
                        <Badge value={p.status} />
                        <span className="text-btn">Review</span>
                      </button>
                    ))
                  ) : (
                    <div className="panel">
                      <Empty
                        title="A place to review agent changes"
                        body="When ChatGPT is connected, its proposed changes appear here. You can inspect each change before applying it."
                      />
                    </div>
                  )}
                </>
              )}
              {isOwner && page === "activity" && (
                <section className="panel activity-list">
                  {activity.length ? (
                    activity.map((a) => (
                      <details key={a.id}>
                        <summary>
                          <span className="activity-icon">
                            <Activity size={16} />
                          </span>
                          <div>
                            <strong>{a.action.replaceAll(".", " · ")}</strong>
                            <small>{a.actor}</small>
                          </div>
                          <time dateTime={a.created_at}>
                            {new Date(a.created_at).toLocaleString(undefined, {
                              dateStyle: "medium",
                              timeStyle: "short",
                            })}
                          </time>
                          <ChevronDown
                            size={16}
                            className="activity-chevron"
                            aria-hidden="true"
                          />
                        </summary>
                        <pre>{JSON.stringify(a.detail, null, 2)}</pre>
                      </details>
                    ))
                  ) : (
                    <Empty
                      title="Your story of progress"
                      body="Changes made by people and approved agent actions will be recorded here."
                    />
                  )}
                </section>
              )}
              {page === "settings" && (
                <WorkspaceSettings
                  onPasswordChanged={(message) => {
                    clearSession();
                    location.hash = "sign-in";
                    setAuthNotice(message);
                  }}
                />
              )}
              <Notifications
                onOpen={(kind, id) =>
                  void api<Row>(`/records/${kind}/${id}`)
                    .then(setDetail)
                    .catch((e) => setError(e.message))
                }
              />
              <GitHubNotifications
                onOpen={(kind, id) =>
                  void api<Row>(`/records/${kind}/${id}`)
                    .then(setDetail)
                    .catch((e) => setError(e.message))
                }
              />
            </>
          )}
        </div>
      </main>
      {editor && !isOwner && editor.kind === "tasks" && editor.row && (
        <Modal title="Update task progress" onClose={() => setEditor(null)}>
          <TaskProgressEditor
            row={editor.row}
            onSaved={() => {
              setEditor(null);
              void saved();
            }}
            onClose={() => setEditor(null)}
          />
        </Modal>
      )}
      {editor && isOwner && (
        <Editor
          kind={editor.kind}
          row={editor.row}
          parent={editor.parent}
          store={store}
          project={project}
          onClose={() => setEditor(null)}
          onSaved={saved}
        />
      )}
      {detail && (
        <Modal title={title(detail)} onClose={() => setDetail(null)}>
          <div className="detail-body">
            <div className="detail-meta">
              <span>
                {detail.reference || singular[detail.kind]} · version {detail.version}
              </span>
              {canEdit(detail) && (
                <button
                  className="secondary"
                  onClick={() => edit(detail.kind, detail)}
                >
                  <Pencil size={15} />
                  Edit
                </button>
              )}
            </div>
            {detail.kind === "projects" && (
              <button
                className="text-btn"
                onClick={() => {
                  setProject(detail.id);
                  go("tasks");
                  setDetail(null);
                }}
              >
                Open project tasks <ArrowUpRight size={15} />
              </button>
            )}
            {Object.entries(detail.data)
              .filter(
                ([k, v]) =>
                  v !== "" &&
                  (v !== null || k === "assignee_id") &&
                  k !== "project_id" &&
                  k !== "parent_task_id",
              )
              .map(([k, v]) => (
                <div className="detail-field" key={k}>
                  <h4>
                    {(
                      {
                        assignee_id: "Assignee",
                        estimate_hours: "Estimated hours",
                        milestone_id: "Milestone",
                      } as Record<string, string>
                    )[k] ||
                      k
                        .replaceAll("_", " ")
                        .replace(/^./, (c) => c.toUpperCase())}
                  </h4>
                  {k === "assignee_id" ? (
                    <p>{memberName(v)}</p>
                  ) : k === "milestone_id" ? (
                    <p>
                      {store.milestones.find((m) => m.id === v)?.data.title ||
                        "Unassigned"}
                    </p>
                  ) : k === "status" || k === "priority" ? (
                    <p>{statusLabel(String(v))}</p>
                  ) : k === "dependencies" ? (
                    (v as string[]).length === 0 ? (
                      <p>No dependencies</p>
                    ) : (
                      <ul>
                        {(v as string[]).map((id) => (
                          <li key={id}>
                            {store.tasks.find((t) => t.id === id)?.data.title ||
                              id}
                          </li>
                        ))}
                      </ul>
                    )
                  ) : k === "totals" ? (
                    <dl className="totals">
                      {Object.entries(v).map(([name, amount]) => (
                        <div key={name}>
                          <dt>{name.replaceAll("_", " ")}</dt>
                          <dd>
                            {money(amount as string, detail.data.currency)}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  ) : k === "lines" ? (
                    <div
                      className="table-wrap"
                      tabIndex={0}
                      role="region"
                      aria-label="Cost lines table"
                    >
                      <table>
                        <thead>
                          <tr>
                            <th>Item</th>
                            <th>Quantity</th>
                            <th>Unit cost</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(v as any[]).map((l, i) => (
                            <tr key={i}>
                              <td>{l.label}</td>
                              <td>{l.quantity}</td>
                              <td>
                                {money(l.unit_cost, detail.data.currency)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : Array.isArray(v) ? (
                    <p>{v.join(", ") || "None"}</p>
                  ) : (
                    <p>{String(v)}</p>
                  )}
                </div>
              ))}
            {detail.kind === "tasks" && (
              <TaskHierarchy
                key={detail.id}
                task={detail}
                tasks={store.tasks}
                owner={isOwner}
                onOpen={setDetail}
                onAdd={() => {
                  setEditor({ kind: "tasks", parent: detail });
                  setDetail(null);
                }}
                onChanged={async () => {
                  await refresh();
                  setDetail(await api<Row>(`/records/tasks/${detail.id}`));
                }}
                onDeleted={async () => {
                  setDetail(null);
                  await saved();
                }}
              />
            )}
            {detail.kind === "projects" && (
              <GitHubProject
                key={detail.id}
                projectId={detail.id}
                tasks={store.tasks}
                owner={isOwner}
                canWrite={account?.role !== "viewer"}
              />
            )}
            {detail.kind === "tasks" && (
              <GitHubTask
                key={detail.id}
                task={detail}
                canWrite={account?.role !== "viewer"}
              />
            )}
            {(detail.kind === "projects" || detail.kind === "tasks") && (
              <CommentsThread
                key={`${detail.kind}:${detail.id}`}
                recordKind={detail.kind}
                recordId={detail.id}
                canWrite={account?.role !== "viewer"}
              />
            )}
          </div>
        </Modal>
      )}
      {proposal && (
        <Modal title={proposal.reference ? `Review ${proposal.reference.toLowerCase()}` : "Review agent proposal"} onClose={() => setProposal(null)}>
          <div className="detail-body">
            <Badge value={proposal.status} />
            <h3>{displayExplanation(proposal.explanation)}</h3>
            <p className="muted">
              All operations apply together. Stale versions or invalid records
              prevent the whole proposal from being applied.
            </p>
            {proposal.operations.some((op) => op.kind === "github_issue") && (
              <p className="callout">
                Approval queues an issue request for delivery. It does not
                confirm GitHub has created the issue. Check the command receipt
                for the result.
              </p>
            )}
            <GitHubProposalDelivery result={proposal.result} />
            {proposal.operations.map((op, i) => {
              const before =
                op.kind === "comments"
                  ? proposal.comment_context?.[op.record_id]
                  : store[op.kind as Kind]?.find((r) => r.id === op.record_id);
              return (
                <section className="operation" key={i}>
                  <h3>
                    {op.action === "create"
                      ? "Create"
                      : op.action === "delete"
                        ? "Delete"
                        : "Update"}{" "}
                    {op.kind === "comments"
                      ? "comment"
                      : op.kind === "github_issue"
                        ? "GitHub issue request"
                        : op.kind === "github_link"
                          ? "GitHub task link"
                          : singular[op.kind as Kind]}{" "}
                    <span>{op.data.title || op.data.name}</span>
                  </h3>
                  {op.expected_version && (
                    <p>
                      Expected version: {op.expected_version} · Current version:{" "}
                      {before?.version ?? "record not found"}
                    </p>
                  )}
                  <div className="diff-grid">
                    <div>
                      <h4>Current</h4>
                      <pre>
                        {before
                          ? JSON.stringify(
                              op.kind === "comments"
                                ? before
                                : cleanData(before),
                              null,
                              2,
                            )
                          : "New record"}
                      </pre>
                    </div>
                    <div>
                      <h4>Proposed</h4>
                      <pre>
                        {op.action === "delete"
                          ? op.kind === "tasks"
                            ? "Task deleted; comments and audit history retained. Subtasks must be detached or explicitly deleted first."
                            : "Comment deleted; replies remain visible."
                          : JSON.stringify(op.data, null, 2)}
                      </pre>
                    </div>
                  </div>
                </section>
              );
            })}
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
          </div>
          {isOwner && proposal.status === "pending" && (
            <footer className="modal-footer">
              <button
                className="secondary danger"
                disabled={busy}
                onClick={() => decision("rejected")}
              >
                Reject proposal
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() => decision("approved")}
              >
                <CheckCheck size={17} />
                {busy ? "Applying…" : "Approve & apply"}
              </button>
            </footer>
          )}
        </Modal>
      )}
      {toast && (
        <div className="toast" role="status">
          <Check size={17} />
          {toast}
        </div>
      )}
    </div>
  );
}

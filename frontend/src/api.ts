export type Kind =
  "projects" | "team" | "tasks" | "scopes" | "costing" | "milestones";
export type Data = Record<string, any>;
export type Row = {
  id: string;
  reference_number?: number;
  reference?: string;
  kind: Kind;
  version: number;
  data: Data;
  created_at: string;
  updated_at: string;
};
export type Proposal = {
  comment_context?: Record<string, any>;
  id: string;
  reference_number?: number;
  reference?: string;
  explanation: string;
  operations: any[];
  status: string;
  result: Row[] | null;
  created_at: string;
};
export const kinds: Kind[] = [
  "projects",
  "team",
  "tasks",
  "scopes",
  "costing",
  "milestones",
];
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const token = sessionStorage.getItem("aq-token");
  const response = await fetch("/api" + path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  const isJson = response.headers
    .get("content-type")
    ?.includes("application/json");
  const data = isJson ? await response.json() : null;
  if (!response.ok) {
    if (response.status === 401 && path !== "/auth/login")
      window.dispatchEvent(new Event("aq-session-expired"));
    throw new Error(
      !data
        ? `Request failed (${response.status}). Please retry. Your changes have not been confirmed.`
        : typeof data.detail === "string"
          ? data.detail
          : JSON.stringify(data.detail),
    );
  }
  if (data === null)
    throw new Error(
      "The server returned an unexpected response. Please retry.",
    );
  return data;
}
export function cleanData(row: Row) {
  const { totals, ...data } = row.data;
  return data;
}

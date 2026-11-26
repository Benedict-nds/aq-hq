// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { api } from "./api";

afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear(); });

test("proxy HTML failures produce a readable error and never claim success", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>unavailable</html>", {status: 502})));
  await expect(api("/records/projects")).rejects.toThrow("Your changes have not been confirmed");
});

test("expired sessions notify the UI and credentials stay in an authorization header", async () => {
  sessionStorage.setItem("aq-token", "synthetic-session");
  const expired = vi.fn();
  window.addEventListener("aq-session-expired", expired);
  const fetcher = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => Response.json({detail: "Session expired"}, {status: 401}));
  vi.stubGlobal("fetch", fetcher);
  await expect(api("/records/projects")).rejects.toThrow("Session expired");
  expect(expired).toHaveBeenCalledOnce();
  expect(fetcher.mock.calls[0][0]).toBe("/api/records/projects");
  expect(new Headers(fetcher.mock.calls[0][1]?.headers).get("Authorization")).toBe("Bearer synthetic-session");
  window.removeEventListener("aq-session-expired", expired);
});

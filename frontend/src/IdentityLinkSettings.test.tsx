// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import IdentityLinkSettings from "./IdentityLinkSettings";
const context = {
  user_id: "production-session-user",
  role: "owner",
  workspace_id: "workspace",
  issuer: "https://production-issuer.example/",
  identities: [],
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
async function review() {
  const user = userEvent.setup();
  render(<IdentityLinkSettings />);
  await user.click(
    screen.getByRole("button", { name: "Link my ChatGPT identity" }),
  );
  await screen.findByLabelText("AQ account ID");
  await user.type(
    screen.getByLabelText("Exact Auth0 User ID"),
    "google-oauth2|explicit-owner",
  );
  await user.click(screen.getByRole("button", { name: "Review exact link" }));
  return user;
}

test("review prepares exact session-derived link without writing; cancel discards it", async () => {
  const fetcher = vi.fn(async (..._args: any[]) => Response.json(context));
  vi.stubGlobal("fetch", fetcher);
  const user = await review();
  expect(screen.getByText(/Nothing has been saved/)).toBeVisible();
  expect(
    screen.getByText(/"user_id": "production-session-user"/),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Link reviewed identity" }),
  ).toBeDisabled();
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher.mock.calls[0][0]).toBe("/api/members/identity-link-context");
  await user.click(
    screen.getByRole("button", { name: "Cancel identity linking" }),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
});
test("explicit confirmation rechecks owner context then uses existing protected API", async () => {
  const fetcher = vi.fn(async (_path: string, init?: RequestInit) =>
    Response.json(init?.method === "POST" ? { id: "link" } : context),
  );
  vi.stubGlobal("fetch", fetcher);
  const user = await review();
  await user.click(screen.getByRole("checkbox"));
  await user.click(
    screen.getByRole("button", { name: "Link reviewed identity" }),
  );
  await screen.findByRole("status");
  const writes = fetcher.mock.calls.filter(
    (call) => call[1]?.method === "POST",
  );
  expect(writes).toHaveLength(1);
  expect(writes[0][0]).toBe("/api/members/identity-link");
  expect(JSON.parse(String(writes[0][1]?.body))).toEqual({
    user_id: context.user_id,
    issuer: context.issuer,
    subject: "google-oauth2|explicit-owner",
  });
  expect(
    fetcher.mock.calls.filter((call) => call[0].endsWith("-context")),
  ).toHaveLength(2);
});
test("changed account or issuer aborts application and never posts", async () => {
  let count = 0;
  const fetcher = vi.fn(async (..._args: any[]) =>
    Response.json(
      ++count === 1
        ? context
        : { ...context, user_id: "different-session-user" },
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  const user = await review();
  await user.click(screen.getByRole("checkbox"));
  await user.click(
    screen.getByRole("button", { name: "Link reviewed identity" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "account or configured issuer changed",
  );
  expect(fetcher).toHaveBeenCalledTimes(2);
});
test("non-owner context never exposes linking form", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json({ detail: "Workspace owner required" }, { status: 403 }),
    ),
  );
  render(<IdentityLinkSettings />);
  await userEvent.click(
    screen.getByRole("button", { name: "Link my ChatGPT identity" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Workspace owner required",
  );
  expect(screen.queryByLabelText("Exact Auth0 User ID")).toBeNull();
});

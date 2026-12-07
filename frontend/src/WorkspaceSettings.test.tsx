// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import WorkspaceSettings, {
  type WorkspaceSettingsData,
} from "./WorkspaceSettings";

const base: WorkspaceSettingsData = {
  workspace: {
    role: "owner",
    name: "AQ delivery workspace",
    owner: "owner@aq.company",
    agent_permissions: ["Read workspace records", "Submit change proposals"],
    approval_requirement:
      "Only the workspace owner can approve or reject proposals.",
  },
  integration: {
    status: "configured",
    configuration_ready: true,
    last_authenticated_request_at: null,
    last_successful_verification_at: null,
    next_step:
      "Authorize AetherQore in ChatGPT, then ask it to read a project and submit a proposal.",
  },
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
function reply(data: WorkspaceSettingsData) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      Response.json(
        url === "/api/github/settings"
          ? { configured: false, owner: false, identity: null }
          : url === "/api/github/identity/pending"
            ? []
            : data,
      ),
    ),
  );
}

test("uses real owner/workspace values and navigation without technical setup controls", async () => {
  reply(base);
  render(<WorkspaceSettings />);
  expect(
    await screen.findByRole("heading", { name: "Workspace & access" }),
  ).toBeVisible();
  expect(screen.getByText("AQ delivery workspace")).toBeVisible();
  expect(screen.getByText("owner@aq.company")).toBeVisible();
  expect(screen.getByText(base.workspace.approval_requirement)).toBeVisible();
  expect(
    screen.getByRole("link", { name: "View audit history" }),
  ).toHaveAttribute("href", "#activity");
  expect(
    screen.getByRole("link", { name: "Review agent proposals" }),
  ).toHaveAttribute("href", "#approvals");
  expect(screen.getByText("Configured", { exact: true })).toBeVisible();
  expect(screen.getByText("No activity recorded")).toBeVisible();
  expect(screen.getByText("Not yet verified")).toBeVisible();
  expect(
    screen.queryByText("Connected", { exact: true }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /connect|diagnostic/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByText(/README|Streamable|OAuth|tunnel|first version/),
  ).not.toBeInTheDocument();
});

test.each([
  ["not_configured", "Setup incomplete", false, null, null],
  [
    "activity_observed",
    "Activity observed",
    true,
    "2026-11-24T10:00:00Z",
    null,
  ],
  [
    "verified",
    "Verified",
    true,
    "2026-11-24T11:00:00Z",
    "2026-11-24T10:30:00Z",
  ],
] as const)(
  "renders backend evidence for %s without inventing connection status",
  async (status, label, ready, activity, verified) => {
    reply({
      ...base,
      integration: {
        ...base.integration,
        status,
        configuration_ready: ready,
        last_authenticated_request_at: activity,
        last_successful_verification_at: verified,
      },
    });
    render(<WorkspaceSettings />);
    await screen.findByRole("heading", { name: "My ChatGPT connection" });
    expect(screen.getAllByText(label, { exact: true }).length).toBeGreaterThan(
      0,
    );
    expect(
      screen.queryByText("Connected", { exact: true }),
    ).not.toBeInTheDocument();
    if (verified)
      expect(
        document.querySelector(`time[datetime="${verified}"]`),
      ).toBeInTheDocument();
    else expect(screen.getByText("Not yet verified")).toBeVisible();
  },
);

test("shows honest loading/error states and retries the supported status endpoint", async () => {
  const fetcher = vi
    .fn()
    .mockRejectedValueOnce(new Error("Temporarily unavailable"))
    .mockResolvedValueOnce(Response.json(base));
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
    url.startsWith("/api/github/")
      ? Promise.resolve(
          Response.json(
            url.endsWith("pending")
              ? []
              : { configured: false, owner: false, identity: null },
          ),
        )
      : fetcher(url, init),
  );
  const user = userEvent.setup();
  render(<WorkspaceSettings />);
  expect(
    screen.getByText("Loading workspace settings…").closest("[role=status]"),
  ).toBeVisible();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Settings are unavailable",
  );
  expect(
    screen.queryByText("Configured", { exact: true }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Refresh status" }));
  await screen.findByText("Configured", { exact: true });
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(fetcher.mock.calls[1][0]).toBe("/api/workspace/settings");
});

test.each(["owner", "member", "viewer"])(
  "personal account controls remain available to %s",
  async (role) => {
    reply({ ...base, workspace: { ...base.workspace, role } });
    render(<WorkspaceSettings />);
    expect(screen.getByRole("heading", { name: "Account" })).toBeVisible();
    expect(screen.queryByLabelText("Current password")).toBeNull();
    await userEvent.click(
      screen.getByRole("button", { name: "Change password" }),
    );
    expect(screen.getByLabelText("Current password")).toHaveAttribute(
      "autocomplete",
      "current-password",
    );
    expect(screen.getByRole("button", { name: "Save password" })).toBeEnabled();
    await screen.findByRole("heading", { name: "Workspace & access" });
    if (role !== "owner")
      expect(
        screen.queryByRole("button", { name: "Manage members" }),
      ).toBeNull();
  },
);

// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { test, expect, afterEach, vi } from "vitest";
import AuthPage from "./AuthPage";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});
const props = { onLogin: vi.fn(), onPasswordChanged: vi.fn() };

test("one native login design for all roles with recovery and no OAuth helper", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(async (..._args: any[]) =>
    Response.json({ access_token: "synthetic-session" }),
  );
  vi.stubGlobal("fetch", fetcher);
  render(<AuthPage route="#sign-in" {...props} />);
  expect(
    screen.getByRole("link", { name: "Forgot password?" }),
  ).toHaveAttribute("href", "#forgot");
  expect(
    screen.queryByText(
      /workspace identity|Owner password access|owner account created/,
    ),
  ).toBeNull();
  await user.type(
    screen.getByLabelText("Email address"),
    "member@example.test",
  );
  await user.type(screen.getByLabelText("Password"), "Personal password 2026");
  await user.click(screen.getByRole("button", { name: "Open workspace" }));
  await waitFor(() => expect(props.onLogin).toHaveBeenCalled());
  expect(sessionStorage.getItem("aq-token")).toBe("synthetic-session");
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
    email: "member@example.test",
    password: "Personal password 2026",
  });
});

test("forgot password displays the neutral response and unavailable delivery honestly", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (..._args: any[]) =>
      Response.json({
        message:
          "Email recovery is currently unavailable. No recovery email was sent. Contact the workspace owner.",
        delivery_available: false,
      }),
    ),
  );
  render(<AuthPage route="#forgot" {...props} />);
  await user.type(
    screen.getByLabelText("Email address"),
    "person@example.test",
  );
  await user.click(
    screen.getByRole("button", { name: "Request password link" }),
  );
  expect(await screen.findByRole("status")).toHaveTextContent(
    "No recovery email was sent",
  );
});

test("invitation requires requesting verification before a password can be chosen", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(async (..._args: any[]) =>
    Response.json({
      message:
        "Verification requested. If delivery succeeds, use the link in your invited email.",
    }),
  );
  vi.stubGlobal("fetch", fetcher);
  render(<AuthPage route="#invite=synthetic-private-invitation" {...props} />);
  expect(screen.queryByLabelText("New password")).toBeNull();
  await user.type(
    screen.getByLabelText("Email address"),
    "invited@example.test",
  );
  await user.click(
    screen.getByRole("button", { name: "Request verification email" }),
  );
  await screen.findByRole("status");
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
    email: "invited@example.test",
    invitation_token: "synthetic-private-invitation",
  });
});

test("reset validates the link, confirms password and revokes the browser session", async () => {
  const user = userEvent.setup();
  const changed = vi.fn();
  const fetcher = vi.fn(async (path: string, _init: any) =>
    Response.json(
      path.endsWith("/check")
        ? { valid: true, purpose: "reset" }
        : {
            message:
              "Your password has been saved. Sign in with your own email and new password.",
          },
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    <AuthPage
      route="#reset=synthetic-reset-capability"
      onLogin={vi.fn()}
      onPasswordChanged={changed}
    />,
  );
  expect(screen.getByText("Checking your link…")).toBeVisible();
  await screen.findByLabelText("New password");
  await user.type(
    screen.getByLabelText("New password"),
    "New unique password 2026!",
  );
  await user.type(
    screen.getByLabelText("Confirm new password"),
    "Different password 2026!",
  );
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Passwords do not match");
  expect(fetcher).toHaveBeenCalledTimes(1);
  await user.clear(screen.getByLabelText("Confirm new password"));
  await user.type(
    screen.getByLabelText("Confirm new password"),
    "New unique password 2026!",
  );
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(await screen.findByRole("status")).toHaveTextContent(
    "password has been saved",
  );
  expect(changed).toHaveBeenCalledTimes(1);
  expect(screen.queryByLabelText("New password")).toBeNull();
});

test("expired links give a useful recovery path without showing a password form", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (..._args: any[]) =>
      Response.json(
        {
          detail:
            "This link is invalid, expired or already used. Request a new link.",
        },
        { status: 410 },
      ),
    ),
  );
  render(
    <AuthPage route="#enroll=expired-verification-capability" {...props} />,
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "expired or already used",
  );
  expect(
    screen.getByRole("link", { name: "Request a new password link" }),
  ).toHaveAttribute("href", "#forgot");
  expect(screen.queryByLabelText("New password")).toBeNull();
});

test.each([
  "#reset=synthetic-reset-capability",
  "#enroll=synthetic-enrollment-capability",
])("eight-character policy and visibility for %s", async (route) => {
  const fetcher = vi.fn(async (path: string, _init: any) =>
    Response.json(
      path.endsWith("/check")
        ? {
            valid: true,
            purpose: route.startsWith("#enroll") ? "enrollment" : "reset",
          }
        : { message: "Your password has been saved." },
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(<AuthPage route={route} {...props} />);
  const user = userEvent.setup();
  const input = await screen.findByLabelText("New password");
  expect(input).toHaveAttribute("minlength", "8");
  expect(input).toHaveAttribute("autocomplete", "new-password");
  await user.type(input, "seven77");
  await user.type(screen.getByLabelText("Confirm new password"), "seven77");
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(fetcher).toHaveBeenCalledTimes(1);
  await user.type(input, "8");
  await user.type(screen.getByLabelText("Confirm new password"), "8");
  await user.click(screen.getByRole("button", { name: "Show new password" }));
  expect(input).toHaveAttribute("type", "text");
  await user.click(
    screen.getByRole("button", { name: "Show confirm new password" }),
  );
  expect(fetcher).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(await screen.findByRole("status")).toHaveTextContent("saved");
  expect(JSON.parse(fetcher.mock.calls[1][1].body).password).toBe("seven778");
});

test("an invalid password-link response has an explicit explanation", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json({ valid: false, purpose: "reset" })),
  );
  render(<AuthPage route="#reset=synthetic-invalid" {...props} />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "expired or is invalid",
  );
  expect(screen.queryByLabelText("New password")).toBeNull();
  expect(
    screen.getByRole("link", { name: "Request a new password link" }),
  ).toHaveAttribute("href", "#forgot");
});

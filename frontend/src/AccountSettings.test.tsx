// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, test, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AccountSettings from "./AccountSettings";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  sessionStorage.clear();
});
async function fill(password = "abcdefgh", confirmation = password) {
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Change password" }));
  await user.type(screen.getByLabelText("Current password"), "old password");
  await user.type(screen.getByLabelText("New password"), password);
  await user.type(screen.getByLabelText("Confirm new password"), confirmation);
  return user;
}
test("validates boundary and mismatch, supports Show/Hide for all fields", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  render(<AccountSettings onPasswordChanged={vi.fn()} />);
  const user = await fill("seven77");
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(fetcher).not.toHaveBeenCalled();
  await user.type(screen.getByLabelText("New password"), "8");
  await user.type(screen.getByLabelText("Confirm new password"), "9");
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(screen.getByRole("alert")).toHaveTextContent("do not match");
  for (const label of [
    "current password",
    "new password",
    "confirm new password",
  ]) {
    await user.click(screen.getByRole("button", { name: `Show ${label}` }));
    expect(
      screen.getByRole("button", { name: `Hide ${label}` }),
    ).toHaveAttribute("type", "button");
  }
});
test("sends only personal password fields once, clears session and reports success", async () => {
  sessionStorage.setItem("aq-token", "synthetic-session");
  let finish!: (value: Response) => void;
  const fetcher = vi.fn(
    (..._args: any[]) =>
      new Promise<Response>((resolve) => {
        finish = resolve;
      }),
  );
  vi.stubGlobal("fetch", fetcher);
  const changed = vi.fn();
  render(<AccountSettings onPasswordChanged={changed} />);
  const user = await fill();
  const button = screen.getByRole("button", { name: "Save password" });
  fireEvent.submit(button.closest("form")!);
  fireEvent.submit(button.closest("form")!);
  expect(fetcher).toHaveBeenCalledOnce();
  expect(
    screen.getByRole("button", { name: "Saving password…" }),
  ).toBeDisabled();
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
    current_password: "old password",
    new_password: "abcdefgh",
    password_confirmation: "abcdefgh",
  });
  finish(Response.json({ message: "Password changed. Sign in again." }));
  expect(await screen.findByRole("status")).toHaveTextContent("Sign in again");
  expect(sessionStorage.getItem("aq-token")).toBeNull();
  expect(changed).toHaveBeenCalledWith("Password changed. Sign in again.");
});
test("incorrect current password preserves session and enables retry", async () => {
  sessionStorage.setItem("aq-token", "synthetic-session");
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json(
        { detail: "Current password is incorrect." },
        { status: 400 },
      ),
    ),
  );
  const changed = vi.fn();
  render(<AccountSettings onPasswordChanged={changed} />);
  const user = await fill();
  await user.click(screen.getByRole("button", { name: "Save password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Current password is incorrect",
  );
  expect(changed).not.toHaveBeenCalled();
  expect(sessionStorage.getItem("aq-token")).toBe("synthetic-session");
  expect(screen.getByRole("button", { name: "Save password" })).toBeEnabled();
});

test("account stays compact until Change password is opened", async () => {
  render(<AccountSettings onPasswordChanged={vi.fn()} />);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByLabelText("Current password")).toBeNull();
  expect(screen.queryByRole("button", { name: "Save password" })).toBeNull();
  const trigger = screen.getByRole("button", { name: "Change password" });
  expect(trigger).toHaveAttribute("aria-haspopup", "dialog");
  await userEvent.click(trigger);
  expect(
    screen.getByRole("dialog", { name: "Change password" }),
  ).toHaveAttribute("aria-modal", "true");
});

test.each(["Cancel", "Close dialog", "Escape"])(
  "%s clears values, visibility and errors, and restores trigger focus",
  async (method) => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    render(<AccountSettings onPasswordChanged={vi.fn()} />);
    const user = await fill("abcdefgh", "different");
    await user.click(screen.getByRole("button", { name: "Show new password" }));
    await user.click(screen.getByRole("button", { name: "Save password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("do not match");
    if (method === "Escape") await user.keyboard("{Escape}");
    else await user.click(screen.getByRole("button", { name: method }));
    expect(screen.queryByRole("dialog")).toBeNull();
    const trigger = screen.getByRole("button", { name: "Change password" });
    expect(trigger).toHaveFocus();
    expect(fetcher).not.toHaveBeenCalled();
    await user.click(trigger);
    for (const label of [
      "Current password",
      "New password",
      "Confirm new password",
    ]) {
      expect(screen.getByLabelText(label)).toHaveValue("");
      expect(screen.getByLabelText(label)).toHaveAttribute("type", "password");
    }
    expect(screen.queryByRole("alert")).toBeNull();
  },
);

test("focus wraps in both directions and cannot move to the background", async () => {
  render(
    <>
      <button>Outside control</button>
      <AccountSettings onPasswordChanged={vi.fn()} />
    </>,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Change password" }));
  const close = screen.getByRole("button", { name: "Close dialog" });
  const save = screen.getByRole("button", { name: "Save password" });
  expect(close).toHaveFocus();
  await user.tab({ shift: true });
  expect(save).toHaveFocus();
  await user.tab();
  expect(close).toHaveFocus();
  screen.getByRole("button", { name: "Outside control" }).focus();
  expect(close).toHaveFocus();
  expect(document.body.style.overflow).toBe("hidden");
  await user.keyboard("{Escape}");
  expect(document.body.style.overflow).not.toBe("hidden");
});

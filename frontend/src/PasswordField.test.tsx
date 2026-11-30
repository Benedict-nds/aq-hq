// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import PasswordField from "./PasswordField";
afterEach(cleanup);

test("Show/Hide preserves password, selection and input focus without submitting", async () => {
  const submitted = vi.fn();
  const user = userEvent.setup();
  function Form() {
    const [value, setValue] = useState("");
    return (
      <form
        onSubmit={(e) => {
          e.preventDefault();
          submitted();
        }}
      >
        <PasswordField
          label="Password"
          autoComplete="current-password"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <button>Sign in</button>
      </form>
    );
  }
  render(<Form />);
  const input = screen.getByLabelText("Password") as HTMLInputElement;
  expect(input).toHaveAttribute("type", "password");
  expect(input).toHaveAttribute("autocomplete", "current-password");
  await user.click(input);
  await user.paste("  spaced pass  ");
  input.setSelectionRange(2, 8);
  await user.click(screen.getByRole("button", { name: "Show password" }));
  await waitFor(() => expect(input).toHaveFocus());
  expect(input).toHaveAttribute("type", "text");
  expect(input).toHaveValue("  spaced pass  ");
  expect(input.selectionStart).toBe(2);
  expect(input.selectionEnd).toBe(8);
  expect(screen.getByRole("button", { name: "Hide password" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await user.tab();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(input).toHaveAttribute("type", "password"));
  expect(input).toHaveValue("  spaced pass  ");
  expect(submitted).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  expect(submitted).toHaveBeenCalledOnce();
});

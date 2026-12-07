// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { useState } from "react";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import Modal from "./Modal";
import Disclosure from "./Disclosure";
afterEach(cleanup);
test("focus trap includes disclosure headers and skips collapsed contents", async () => {
  function Example() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button className="secondary" onClick={() => setOpen(true)}>
          Open review
        </button>
        {open && (
          <Modal title="Review" onClose={() => setOpen(false)}>
            <button className="secondary">Visible action</button>
            <Disclosure title="Advanced options">
              <button className="secondary">Hidden action</button>
            </Disclosure>
          </Modal>
        )}
      </>
    );
  }
  const user = userEvent.setup();
  render(<Example />);
  await user.click(screen.getByRole("button", { name: "Open review" }));
  expect(screen.getByRole("button", { name: "Close dialog" })).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("button", { name: "Visible action" })).toHaveFocus();
  await user.tab();
  expect(screen.getByText("Advanced options").closest("summary")).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("button", { name: "Close dialog" })).toHaveFocus();
  await user.click(screen.getByText("Advanced options"));
  screen.getByRole("button", { name: "Hidden action" }).focus();
  await user.tab();
  expect(screen.getByRole("button", { name: "Close dialog" })).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("button", { name: "Open review" })).toHaveFocus();
});

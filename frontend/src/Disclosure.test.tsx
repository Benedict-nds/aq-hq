// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import Disclosure from "./Disclosure";
afterEach(cleanup);
test("section stays collapsed until explicitly opened and keeps content accessible", async () => {
  const { container } = render(
    <Disclosure title="Section controls">
      <button className="secondary">Perform action</button>
    </Disclosure>,
  );
  const details = container.querySelector("details")!;
  expect(details.open).toBe(false);
  expect(
    screen.getByRole("button", { name: "Perform action", hidden: true }),
  ).not.toBeVisible();
  await userEvent.click(screen.getByText("Section controls"));
  expect(details.open).toBe(true);
  expect(screen.getByRole("button", { name: "Perform action" })).toBeVisible();
  await userEvent.click(screen.getByText("Section controls"));
  expect(details.open).toBe(false);
});

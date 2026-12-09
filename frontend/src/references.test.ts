import { expect, test } from "vitest";
import { readableReferences } from "./references";
test("known UUIDs and commit hashes are shortened only for display", () => {
  const id = "2aac35a8-f8e9-43b9-9a45-a2679c389d86";
  const original = `Replaces ${id} after commit ce0ec22bed0e8eb466bace47bd7c37bff90b4e45`;
  expect(readableReferences(original, [{ id, reference: "Proposal #123" }])).toBe("Replaces Proposal #123 after commit ce0ec22");
  expect(original).toContain(id);
  expect(readableReferences(id, [])).toBe(id);
});

// @vitest-environment node
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import ts from "typescript";
import { expect, test } from "vitest";

test("every button in production components declares a styled control variant", () => {
  const failures = [];
  for (const name of readdirSync(resolve("src")).filter(
    (n) => n.endsWith(".tsx") && !n.includes(".test."),
  )) {
    const source = ts.createSourceFile(
      name,
      readFileSync(resolve("src", name), "utf8"),
      ts.ScriptTarget.Latest,
      true,
      ts.ScriptKind.TSX,
    );
    function visit(node) {
      if (
        (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) &&
        node.tagName.getText(source) === "button"
      ) {
        const styled = node.attributes.properties.some(
          (a) =>
            ts.isJsxAttribute(a) &&
            a.name.getText(source) === "className" &&
            a.initializer,
        );
        if (!styled)
          failures.push(
            `${name}:${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}`,
          );
      }
      ts.forEachChild(node, visit);
    }
    visit(source);
  }
  expect(
    failures,
    "Buttons must use AQ's primary, secondary, text or purpose-specific control style",
  ).toEqual([]);
});

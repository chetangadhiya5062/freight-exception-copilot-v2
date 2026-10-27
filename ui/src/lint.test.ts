// @vitest-environment node
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

// Proves the ESLint rules of rule 1 (no number parsing) and rule 7 (no raw HTML) are live, so
// they cannot vanish from eslint.config.js without a test failing.
const eslint = new ESLint();

async function messages(code: string) {
  const [result] = await eslint.lintText(code, { filePath: "src/fixture.tsx" });
  return result?.messages ?? [];
}

const BANNED: Record<string, string> = {
  "Number()": "export const f = (s: string) => Number(s);",
  parseFloat: "export const f = (s: string) => parseFloat(s);",
  parseInt: "export const f = (s: string) => parseInt(s, 10);",
  "Number.parseFloat": "export const f = (s: string) => Number.parseFloat(s);",
  "Number.parseInt": "export const f = (s: string) => Number.parseInt(s, 10);",
  "unary +": "export const f = (s: string) => +s;",
  dangerouslySetInnerHTML:
    "export const C = ({ h }: { h: string }) => <div dangerouslySetInnerHTML={{ __html: h }} />;",
};

describe("eslint guards", () => {
  for (const [name, code] of Object.entries(BANNED)) {
    it(`reports ${name}`, async () => {
      const found = await messages(code);
      expect(found.some((m) => m.ruleId === "no-restricted-syntax")).toBe(true);
    });
  }

  it("accepts plain string handling", async () => {
    const found = await messages("export const f = (s: string) => s.trim();");
    expect(found).toEqual([]);
  });
});

import { describe, expect, it } from "vitest";
import type { FindingOut } from "./api";
import { readableFacts } from "./facts";

const finding = (rule_id: string, message: string, values: Record<string, unknown>): FindingOut => ({
  rule_id,
  severity: "critical",
  message,
  values,
  evidence: ["tool:x"],
  hypothesis: null,
  evidence_boxes: [],
});

const HTS = finding("HTS_MISMATCH", "HTS classification differs across documents", {
  commercial_invoice: "8471.50.0150",
  entry_summary_draft: "8471.30.0100",
});
const WEIGHT = finding("WEIGHT_VARIANCE", "Gross weight differs by 360 kg (19.6%)", {
  packing_list: "1840",
  house_bl: "1480",
});
const HTS_FACT =
  "HTS_MISMATCH: HTS classification differs across documents {'commercial_invoice': '8471.50.0150', 'entry_summary_draft': '8471.30.0100'}";
const WEIGHT_FACT =
  "WEIGHT_VARIANCE: Gross weight differs by 360 kg (19.6%) {'packing_list': '1840', 'house_bl': '1480'}";

describe("readableFacts", () => {
  it("shows a dict repr as readable text built from the finding's values", () => {
    const [out] = readableFacts([HTS_FACT], [HTS]);
    expect(out).toBe(
      "HTS_MISMATCH: HTS classification differs across documents - commercial invoice: 8471.50.0150, entry summary draft: 8471.30.0100",
    );
    expect(out).not.toContain("{'");
  });

  it("matches by rule_id, not by position: findings in another order than the facts", () => {
    const out = readableFacts([HTS_FACT, WEIGHT_FACT], [WEIGHT, HTS]);
    expect(out[0]).toContain("commercial invoice: 8471.50.0150");
    expect(out[1]).toContain("packing list: 1840, house bl: 1480");
    expect(out.join("")).not.toContain("{'");
  });

  it("falls back to the raw fact when two findings share the rule_id", () => {
    const again = finding("HTS_MISMATCH", "HTS classification differs across documents", { a: "b" });
    expect(readableFacts([HTS_FACT], [HTS, again])).toEqual([HTS_FACT]);
  });

  it("falls back to the raw fact when no finding has the rule_id", () => {
    expect(readableFacts([HTS_FACT], [WEIGHT])).toEqual([HTS_FACT]);
    expect(readableFacts([HTS_FACT], [])).toEqual([HTS_FACT]);
  });

  it("falls back when the message in the fact is not the finding's message", () => {
    const other = finding("HTS_MISMATCH", "Something else", { a: "b" });
    expect(readableFacts([HTS_FACT], [other])).toEqual([HTS_FACT]);
  });

  it("leaves other facts unchanged and keeps their order", () => {
    const plain = "Last free day 2026-10-02; 5 chargeable days so far";
    expect(readableFacts([plain, HTS_FACT], [HTS])[0]).toBe(plain);
  });

  it("shows non-string values as JSON text and never as a number type", () => {
    const f = finding("X_RULE", "msg", { nested: { a: "b" }, ok: true });
    const [out] = readableFacts(["X_RULE: msg {'nested': {'a': 'b'}, 'ok': True}"], [f]);
    expect(out).toBe('X_RULE: msg - nested: {"a":"b"}, ok: true');
  });
});

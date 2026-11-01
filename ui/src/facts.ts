import type { FindingOut } from "./api";

// Facts reach the UI as text built in Python ("RULE: message {'key': 'value'}"). The structured
// values are on the finding, so the UI re-formats from those. A fact is matched to a finding by
// rule_id only; anything unclear is shown as sent.
const text = (v: unknown): string => (typeof v === "string" ? v : JSON.stringify(v));

function readable(fact: string, findings: FindingOut[]): string {
  const hits = findings.filter((f) => fact.startsWith(`${f.rule_id}: `));
  const [f] = hits;
  if (hits.length !== 1 || f === undefined) return fact;
  const head = `${f.rule_id}: ${f.message} `;
  if (!fact.startsWith(head) || !fact.slice(head.length).startsWith("{") || !fact.endsWith("}"))
    return fact;
  const pairs = Object.entries(f.values).map(([k, v]) => `${k.replaceAll("_", " ")}: ${text(v)}`);
  return pairs.length === 0 ? `${f.rule_id}: ${f.message}` : `${f.rule_id}: ${f.message} - ${pairs.join(", ")}`;
}

export const readableFacts = (facts: string[], findings: FindingOut[]): string[] =>
  facts.map((fact) => readable(fact, findings));

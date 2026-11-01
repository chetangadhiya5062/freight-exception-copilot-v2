// Colour plus text: the words are always on screen, colour only adds emphasis (accessibility).
// Kinds are decoration only; an unknown value gets the neutral one and still shows its text.
const SEVERITY_KIND: Record<string, string> = { critical: "danger", warning: "warn", info: "info" };
const STATE_KIND: Record<string, string> = {
  RESOLVED: "ok",
  AWAITING_APPROVAL: "warn",
  ESCALATED: "danger",
};

export function SeverityBadge({ severity }: { severity: string }) {
  return (
    <span data-testid="severity-badge" className={`badge badge-${SEVERITY_KIND[severity] ?? "neutral"}`}>
      {severity}
    </span>
  );
}

export function StateBadge({ state }: { state: string }) {
  return (
    <span data-testid="state-badge" className={`badge badge-${STATE_KIND[state] ?? "neutral"}`}>
      {state}
    </span>
  );
}

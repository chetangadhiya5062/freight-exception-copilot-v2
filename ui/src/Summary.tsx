import type { FindingOut, ProposalOut } from "./api";
import { SeverityBadge, StateBadge } from "./Badge";

// Every value is taken as sent by the API. Nothing is computed here; a missing value says so.
const NA = "not available";
const show = (v: unknown): string => (typeof v === "string" ? v : NA);

export function Summary({
  container,
  state,
  findings,
  proposal,
}: {
  container: string | null;
  state: string;
  findings: FindingOut[];
  proposal: ProposalOut | null;
}) {
  const money = proposal?.money ?? {};
  const dispute = proposal?.actions.find((a) => a.action_type === "send_dd_dispute");
  const perDay = money.demurrage_next_day;
  return (
    <section aria-label="Case summary" className="card">
      <p>
        Container <strong>{container ?? NA}</strong> <StateBadge state={state} />
      </p>
      <h3>What is wrong</h3>
      {findings.length === 0 ? (
        <p>No findings.</p>
      ) : (
        <ul aria-label="Findings summary">
          {findings.map((f, i) => (
            <li key={i}>
              <SeverityBadge severity={f.severity} /> {f.message}
            </li>
          ))}
        </ul>
      )}
      <h3>Cost running</h3>
      <p>
        Demurrage so far: {show(money.demurrage_accrued)} (
        {typeof perDay === "string" ? `+${perDay} per day` : `per day: ${NA}`})
      </p>
      {dispute !== undefined && <p>Dispute by: {show(dispute.payload.dispute_by)}</p>}
      <h3>To approve</h3>
      {proposal === null || proposal.actions.length === 0 ? (
        <p>No actions to approve.</p>
      ) : (
        <ul aria-label="To approve">
          {proposal.actions.map((a) => (
            <li key={a.index}>
              Action {a.index + 1} of {proposal.actions.length}: {a.action_type} ({a.required_role})
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

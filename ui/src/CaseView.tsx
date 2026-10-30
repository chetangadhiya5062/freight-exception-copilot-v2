import { useState } from "react";
import { getCase, getFindings, getProposal, getReview, ApiError } from "./api";
import type { Box, ProposalOut } from "./api";
import { Actions } from "./Actions";
import { PageView } from "./PageView";
import { REASON_LABELS } from "./reasons";
import { useCaseEvents } from "./useCaseEvents";
import { useLoad } from "./useLoad";

// Everything below is rendered as React text children, never as markup (rule 7).
const show = (v: unknown): string => (typeof v === "string" ? v : JSON.stringify(v));

async function proposalOrNull(caseRef: string): Promise<ProposalOut | null> {
  try {
    return await getProposal(caseRef);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

async function loadCase(caseRef: string) {
  const [c, findings, proposal, review] = await Promise.all([
    getCase(caseRef),
    getFindings(caseRef),
    proposalOrNull(caseRef),
    getReview(caseRef),
  ]);
  return { c, findings, proposal, review };
}

export function CaseView({ caseRef, onBack }: { caseRef: string; onBack: () => void }) {
  const state = useLoad(() => loadCase(caseRef));
  return (
    <section>
      <button type="button" onClick={onBack}>
        Back to queue
      </button>
      <h2>{caseRef}</h2>
      {state.status === "loading" && <p>Loading case...</p>}
      {state.status === "error" && <p role="alert">Could not load case: {state.message}</p>}
      {state.status === "ok" && <Loaded caseRef={caseRef} {...state.data} />}
    </section>
  );
}

type Data = Awaited<ReturnType<typeof loadCase>>;

const CONNECTION_TEXT = {
  connecting: "Connecting to live updates...",
  live: "Live updates on.",
  reconnecting: "Live updates interrupted; reconnecting...",
  finished: "Case finished; live updates stopped.",
};

function Loaded({ caseRef, c, findings, proposal, review }: Data & { caseRef: string }) {
  const { status, connection } = useCaseEvents(caseRef);
  const [selected, setSelected] = useState<Box | null>(null);
  const select = (b: Box) => setSelected({ doc_ref: b.doc_ref, page: b.page, bbox: b.bbox });
  return (
    <>
      <p>
        Container {c.container_no ?? "-"} - state {status?.state ?? c.state} - created{" "}
        {c.created_at}
      </p>
      <p role="status" aria-label="Live updates">
        {CONNECTION_TEXT[connection]}
      </p>

      <h3>Findings</h3>
      {findings.length === 0 && <p>No findings.</p>}
      <ul>
        {findings.map((f, i) => (
          <li key={i}>
            <strong>{f.rule_id}</strong> ({f.severity}): {f.message}
            <div>Evidence: {f.evidence.join(", ")}</div>
            {f.evidence_boxes.map((b) => (
              <button type="button" key={b.ref} onClick={() => select(b)}>
                Show box {b.ref}
              </button>
            ))}
            {f.hypothesis !== null && <div>Assumption to confirm: {f.hypothesis}</div>}
          </li>
        ))}
      </ul>

      <h3>Proposal</h3>
      {proposal === null ? (
        <p>No proposal for this case.</p>
      ) : (
        <>
          <h4>Facts</h4>
          <ul aria-label="Facts">
            {proposal.facts.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
          <h4>Assumptions (to confirm)</h4>
          <ul aria-label="Assumptions">
            {proposal.assumptions.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
          <h4>Open questions</h4>
          <ul aria-label="Open questions">
            {proposal.open_questions.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
          <h4>Money (USD, exact)</h4>
          <dl aria-label="Money">
            {Object.entries(proposal.money).map(([k, v]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <h4>Proposed actions</h4>
          <Actions caseRef={caseRef} actions={proposal.actions} status={status?.actions ?? null} />
        </>
      )}

      <h3>Why fields were routed to review</h3>
      {review.second_reading === "not_stored" && (
        <p>
          This case stores one reading per field, so every field also carries the reason that no
          second reading exists. Cross-document reasons are the ones to look at first.
        </p>
      )}
      {review.fields.length === 0 ? (
        <p>No stored review fields for this case.</p>
      ) : (
        <>
          <table aria-label="Review routing">
            <thead>
              <tr>
                <th>Document</th>
                <th>Field</th>
                <th>Value</th>
                <th>Reasons</th>
                <th>Box</th>
              </tr>
            </thead>
            <tbody>
              {review.fields.map((f) => (
                <tr key={`${f.doc_ref}/${f.field}`}>
                  <td>{f.doc_ref}</td>
                  <td>{f.field}</td>
                  <td>{show(f.value)}</td>
                  <td>
                    {f.reasons.length === 0 ? (
                      "-"
                    ) : (
                      <ul>
                        {f.reasons.map((r) => (
                          <li key={r}>
                            <code>{r}</code>: {REASON_LABELS[r] ?? r}
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td>
                    {f.page !== null && f.bbox !== null ? (
                      <button
                        type="button"
                        onClick={() => select({ doc_ref: f.doc_ref, page: f.page!, bbox: f.bbox! })}
                      >
                        Show {f.field} box
                      </button>
                    ) : (
                      "not stored"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <PageView frame={review.page_frame} fields={review.fields} selected={selected} />
        </>
      )}
    </>
  );
}

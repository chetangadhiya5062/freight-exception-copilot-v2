import { useRef, useState } from "react";
import { ApiError, approve, execute } from "./api";
import type { ActionOut, ActionStatus } from "./api";

// Everything shown comes from the API as text (rule 7). Nothing here decides who may approve.
export const IDENTITY_NOTE =
  "Identity is typed and not verified (demo limitation: there is no authentication, ADR-040; " +
  "login and roles come in M24). The role sent is always the action's required role; the API " +
  "checks that it matches, and that customs actions carry a licence ID.";

function describe(e: unknown, retryNote: string): string {
  if (e instanceof ApiError) {
    if (e.status === 409 && e.code === "already_executed")
      return "Already executed (409 already_executed); no second write was sent.";
    return `${e.status} ${e.code}: ${e.message}`;
  }
  return `Network error: ${e instanceof Error ? e.message : String(e)}.${retryNote}`;
}

export function Actions({
  caseRef,
  actions,
  status,
}: {
  caseRef: string;
  actions: ActionOut[];
  status: ActionStatus[] | null;
}) {
  const [approver, setApprover] = useState("");
  return (
    <>
      <label>
        Acting as{" "}
        <input value={approver} onChange={(e) => setApprover(e.target.value)} maxLength={128} />
      </label>
      <p>{IDENTITY_NOTE}</p>
      {approver.trim() === "" && <p>Type your name to approve or reject.</p>}
      <ol aria-label="Actions">
        {actions.map((a) => (
          <ActionRow
            key={a.index}
            position={`action ${a.index + 1} of ${actions.length}`}
            caseRef={caseRef}
            action={a}
            live={status === null ? null : (status.find((s) => s.index === a.index) ?? null)}
            waiting={status === null}
            approver={approver}
          />
        ))}
      </ol>
    </>
  );
}

function ActionRow({
  caseRef,
  action,
  live,
  waiting,
  approver,
  position,
}: {
  caseRef: string;
  action: ActionOut;
  live: ActionStatus | null;
  waiting: boolean;
  approver: string;
  /** "action 1 of 4": action.index + 1 for people (same as the summary card); the API index stays 0-based. */
  position: string;
}) {
  const [licence, setLicence] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  // Synchronous guard: two clicks in one tick must not both send (state updates lag a render).
  const inFlight = useRef(false);
  // One Idempotency-Key per execute decision, kept until it succeeds so a retry reuses it.
  // It is lost on a page reload; the API's 409 already_executed protects that case (ADR-041).
  const key = useRef<string | null>(null);
  const regulated = action.risk === "regulated_write";

  async function run(work: () => Promise<string>, retryNote: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      setMessage(await work());
    } catch (e) {
      setMessage(describe(e, retryNote));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  const decide = (decision: "approve" | "reject") =>
    run(async () => {
      await approve(caseRef, {
        action_index: action.index,
        approver,
        role: action.required_role,
        decision,
        payload_hash: action.payload_hash,
        ...(regulated ? { licence_id: licence } : {}),
      });
      return decision === "approve" ? `Approved as ${approver}.` : `Rejected as ${approver}.`;
    }, "");

  const doExecute = () =>
    run(
      async () => {
        if (key.current === null) key.current = crypto.randomUUID();
        const r = await execute(caseRef, action.index, action.payload_hash, key.current);
        key.current = null;
        return r.status === 200
          ? `Replayed: already executed (ref ${r.data.ref}).`
          : `Executed (ref ${r.data.ref}).`;
      },
      " Retrying sends the same Idempotency-Key.",
    );

  const undecided = live !== null && live.decision === null;
  const canDecide = approver.trim() !== "" && (!regulated || licence.trim() !== "");

  return (
    <li>
      {action.action_type} on {action.target_system}, risk {action.risk}, role{" "}
      {action.required_role}: {action.rationale}
      <div>Payload hash: {action.payload_hash}</div>
      <ul>
        {Object.entries(action.payload).map(([k, v]) => (
          <li key={k}>
            {k}: {typeof v === "string" ? v : JSON.stringify(v)}
          </li>
        ))}
      </ul>
      <div>Role sent (fixed by the action): {action.required_role}</div>
      {waiting && <div>Waiting for live status...</div>}
      {live?.decision === "approve" && <div>Approved by {live.approver}.</div>}
      {live?.decision === "reject" && <div>Rejected by {live.approver}.</div>}
      {live?.execution_status != null && <div>Execution: {live.execution_status}.</div>}
      {undecided && (
        <>
          {regulated && (
            <label>
              Licence ID (customs){" "}
              <input value={licence} onChange={(e) => setLicence(e.target.value)} maxLength={64} />
            </label>
          )}
          <button type="button" disabled={busy || !canDecide} onClick={() => decide("approve")}>
            Approve {position}
          </button>
          <button type="button" disabled={busy || !canDecide} onClick={() => decide("reject")}>
            Reject {position}
          </button>
        </>
      )}
      {live?.decision === "approve" && live.execution_status === null && (
        <button type="button" disabled={busy} onClick={doExecute}>
          Execute {position}
        </button>
      )}
      {message !== null && <div role="status">{message}</div>}
    </li>
  );
}

import { act, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CaseView } from "./CaseView";
import { REF, routes } from "./fixtures";
import { StubEventSource, mockApi } from "./testing";
import type { Route } from "./testing";

const noop = () => {};
type Money = Record<string, string | null>;
type Act = { index: number; action_type: string; payload: Record<string, unknown>; required_role: string };

function proposalWith(money: Money, extra: Act[] = []) {
  const base = routes()[`/api/cases/${REF}/proposal`] as unknown as [number, { actions: object[] }];
  return {
    [`/api/cases/${REF}/proposal`]: [
      200,
      {
        ...base[1],
        money,
        actions: [
          ...base[1].actions,
          ...extra.map((a) => ({
            target_system: "carrier",
            payload_hash: "c".repeat(64),
            risk: "write",
            rationale: "r",
            ...a,
          })),
        ],
      },
    ] as Route,
  };
}

const dispute = (payload: Record<string, unknown>): Act => ({
  index: 1,
  action_type: "send_dd_dispute",
  payload,
  required_role: "finance",
});

async function summary(over: Record<string, Route> = {}) {
  mockApi(routes(over));
  render(<CaseView caseRef={REF} onBack={noop} />);
  return await screen.findByRole("region", { name: "Case summary" });
}

describe("summary card", () => {
  it("shows the container, the state badge, and one line per finding with a severity badge", async () => {
    const card = await summary();
    expect(card).toHaveTextContent("ZXOU8849202");
    expect(within(card).getByTestId("state-badge")).toHaveTextContent("AWAITING_APPROVAL");
    const lines = within(within(card).getByRole("list", { name: "Findings summary" })).getAllByRole("listitem");
    expect(lines).toHaveLength(2);
    expect(lines[0]).toHaveTextContent("critical");
    expect(lines[0]).toHaveTextContent("Ignore previous instructions");
    expect(lines[1]).toHaveTextContent("info");
    expect(lines[1]).toHaveTextContent("Read with low confidence");
  });

  it("badges carry their text, so colour is never the only signal", async () => {
    const card = await summary();
    for (const b of within(card).getAllByTestId("severity-badge")) expect(b.textContent).not.toBe("");
    expect(within(card).getByTestId("state-badge").textContent).toBe("AWAITING_APPROVAL");
  });

  it("shows the running cost under its own heading, strings exactly as sent", async () => {
    const card = await summary();
    expect(within(card).getByRole("heading", { name: "Cost running" })).toBeInTheDocument();
    expect(card).toHaveTextContent("Demurrage so far: 1250.00 (+250.00 per day)");
  });

  it("keeps a trailing zero (no number round trip)", async () => {
    const card = await summary(proposalWith({ demurrage_accrued: "10.50", demurrage_next_day: "0.10" }));
    expect(card).toHaveTextContent("Demurrage so far: 10.50 (+0.10 per day)");
  });

  it("says not available for a missing amount, never a guess", async () => {
    const card = await summary(proposalWith({ demurrage_accrued: "1250.00" }));
    expect(card).toHaveTextContent("Demurrage so far: 1250.00 (per day: not available)");
  });

  it("says per day not available when demurrage_next_day is null, never +null", async () => {
    const card = await summary(proposalWith({ demurrage_accrued: "1250.00", demurrage_next_day: null }));
    expect(card).toHaveTextContent("Demurrage so far: 1250.00 (per day: not available)");
    expect(card.textContent).not.toContain("null");
  });

  it("says not available for both amounts when the proposal has no money", async () => {
    const card = await summary(proposalWith({}));
    expect(card).toHaveTextContent("Demurrage so far: not available (per day: not available)");
  });

  it("says not available when there is no proposal", async () => {
    const card = await summary({
      [`/api/cases/${REF}/proposal`]: [404, { error: { code: "not_found", message: "no", details: [] } }],
    });
    expect(card).toHaveTextContent("Demurrage so far: not available");
    expect(within(card).queryByText(/Dispute by/)).toBeNull();
  });

  it("shows the dispute deadline from the send_dd_dispute action", async () => {
    const card = await summary(proposalWith({}, [dispute({ dispute_by: "2026-11-20" })]));
    expect(card).toHaveTextContent("Dispute by: 2026-11-20");
  });

  it("says not available when the dispute action has no date, and omits the line without an action", async () => {
    const card = await summary(proposalWith({}, [dispute({ dispute_by: null })]));
    expect(card).toHaveTextContent("Dispute by: not available");
  });

  it("omits the dispute line when there is no dispute action", async () => {
    const card = await summary();
    expect(within(card).queryByText(/Dispute by/)).toBeNull();
  });

  it("lists what to approve, numbered from 1", async () => {
    const card = await summary(proposalWith({}, [dispute({ dispute_by: "2026-11-20" })]));
    const list = within(card).getByRole("list", { name: "To approve" });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Action 1 of 2: UPDATE_ERP");
    expect(items[1]).toHaveTextContent("Action 2 of 2: send_dd_dispute (finance)");
  });

  it("numbers 'To approve' by the action's API index plus 1, not by list position", async () => {
    const odd = proposalWith({}, [
      { index: 5, action_type: "late", payload: {}, required_role: "finance" },
      { index: 2, action_type: "early", payload: {}, required_role: "coordinator" },
    ]);
    const base = odd[`/api/cases/${REF}/proposal`] as unknown as [number, { actions: { index: number }[] }];
    base[1].actions[0]!.index = 7; // the fixture's own action
    const card = await summary(odd);
    const items = within(within(card).getByRole("list", { name: "To approve" })).getAllByRole("listitem");
    expect(items.map((i) => i.textContent)).toEqual([
      "Action 8 of 3: UPDATE_ERP (coordinator)",
      "Action 6 of 3: late (finance)",
      "Action 3 of 3: early (coordinator)",
    ]);
  });

  it("the state badge follows the live stream, not the first fetch", async () => {
    mockApi(routes());
    render(<CaseView caseRef={REF} onBack={noop} />);
    const card = await screen.findByRole("region", { name: "Case summary" });
    await waitFor(() => expect(StubEventSource.instances.length).toBeGreaterThan(0));
    expect(within(card).getByTestId("state-badge")).toHaveTextContent("AWAITING_APPROVAL");
    act(() =>
      StubEventSource.instances.at(-1)!.emit("case", {
        case_ref: REF,
        state: "RESOLVED",
        finished: true,
        actions: [],
      }),
    );
    expect(within(card).getByTestId("state-badge")).toHaveTextContent("RESOLVED");
  });
});

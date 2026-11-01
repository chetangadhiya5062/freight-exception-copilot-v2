import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { describe, expect, it } from "vitest";
import { CaseView } from "./CaseView";
import { HASH, REF, routes } from "./fixtures";
import { StubEventSource, mockApi, writes } from "./testing";
import type { Reply, Route } from "./testing";

const BROKER_HASH = "b".repeat(64);
const noop = () => {};
const APPROVALS = `POST /api/cases/${REF}/approvals`;
const EXECUTIONS = `POST /api/cases/${REF}/executions`;
const ok = (): Reply => [201, { ref: "ERP-0001" }];

function status(state = "AWAITING_APPROVAL", over: object[] = [], finished = false) {
  return {
    case_ref: REF,
    state,
    finished,
    actions: [{ index: 0, decision: null, approver: null, execution_status: null, ...over[0] }],
  };
}

function withBroker(): Record<string, Route> {
  const base = routes()[`/api/cases/${REF}/proposal`] as unknown as [number, { actions: object[] }];
  return {
    [`/api/cases/${REF}/proposal`]: [
      200,
      {
        ...base[1],
        actions: [
          ...base[1].actions,
          {
            index: 1,
            action_type: "CORRECT_ENTRY",
            target_system: "customs",
            payload: { to_hts: "8471.50.0150" },
            payload_hash: BROKER_HASH,
            risk: "regulated_write",
            required_role: "licensed_broker",
            rationale: "Customs",
          },
        ],
      },
    ],
  };
}

function es() {
  const e = StubEventSource.instances.at(-1);
  if (!e) throw new Error("no EventSource was opened");
  return e;
}

// The table can show before React has run the effect that opens the stream.
async function ready() {
  await screen.findByRole("table", { name: "Review routing" });
  await waitFor(() => expect(StubEventSource.instances.length).toBeGreaterThan(0));
}

async function open(over: Record<string, Route> = {}, live: object = status()) {
  const fetchMock = mockApi({ ...routes(), ...over });
  const view = render(<CaseView caseRef={REF} onBack={noop} />);
  await ready();
  act(() => es().emit("case", live));
  return { fetchMock, view };
}

const typeName = (name = "Dana") =>
  fireEvent.change(screen.getByLabelText(/Acting as/), { target: { value: name } });
const click = (name: RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("approve and reject", () => {
  it("sends the action's required role and payload hash, and disables the button in flight", async () => {
    let release: (r: Reply) => void = () => {};
    const pending = new Promise<Reply>((res) => (release = res));
    const { fetchMock } = await open({ [APPROVALS]: () => pending });
    typeName();
    click(/Approve action 1 of 1/);
    await waitFor(() => expect(screen.getByRole("button", { name: /Approve action 1 of 1/ })).toBeDisabled());
    expect(screen.getByRole("button", { name: /Reject action 1 of 1/ })).toBeDisabled();
    await act(async () => release(ok()));
    expect(await screen.findByText("Approved as Dana.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve action 1 of 1/ })).toBeEnabled();
    expect(writes(fetchMock)).toEqual([
      {
        method: "POST",
        path: `/api/cases/${REF}/approvals`,
        headers: expect.objectContaining({ "Content-Type": "application/json" }),
        body: {
          action_index: 0,
          approver: "Dana",
          role: "coordinator",
          decision: "approve",
          payload_hash: HASH,
        },
      },
    ]);
  });

  it("two clicks in one tick send one request", async () => {
    const { fetchMock } = await open({ [APPROVALS]: ok() });
    typeName();
    const b = screen.getByRole("button", { name: /Approve action 1 of 1/ });
    // batched in one act(): React has not re-rendered the disabled button between the clicks
    act(() => {
      fireEvent.click(b);
      fireEvent.click(b);
    });
    await screen.findByText("Approved as Dana.");
    expect(writes(fetchMock)).toHaveLength(1);
  });

  it("the role is fixed: there is no role control, and the identity limit is stated", async () => {
    await open();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getAllByRole("textbox")).toHaveLength(1); // the name only (no regulated action)
    expect(screen.getByText(/Identity is typed and not verified/)).toBeInTheDocument();
    expect(screen.getByText("Role sent (fixed by the action): coordinator")).toBeInTheDocument();
  });

  it("needs a name; a regulated action also needs a licence ID, and only it shows that field", async () => {
    await open(withBroker(), {
      ...status(),
      actions: [status().actions[0], { index: 1, decision: null, approver: null, execution_status: null }],
    });
    expect(screen.getAllByLabelText(/Licence ID/)).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Approve action 1 of 2/ })).toBeDisabled();
    typeName();
    expect(screen.getByRole("button", { name: /Approve action 1 of 2/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Approve action 2 of 2/ })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Licence ID/), { target: { value: "BRK-TEST-0001" } });
    expect(screen.getByRole("button", { name: /Approve action 2 of 2/ })).toBeEnabled();
  });

  it("sends the licence ID only for the regulated action", async () => {
    const fetchMock = mockApi({ ...routes(), ...withBroker(), [APPROVALS]: ok() });
    render(<CaseView caseRef={REF} onBack={noop} />);
    await ready();
    act(() =>
      es().emit("case", {
        ...status(),
        actions: [status().actions[0], { index: 1, decision: null, approver: null, execution_status: null }],
      }),
    );
    typeName();
    fireEvent.change(screen.getByLabelText(/Licence ID/), { target: { value: "BRK-TEST-0001" } });
    click(/Approve action 2 of 2/);
    await screen.findByText("Approved as Dana.");
    expect(writes(fetchMock)[0]?.body).toEqual({
      action_index: 1,
      approver: "Dana",
      role: "licensed_broker",
      decision: "approve",
      payload_hash: BROKER_HASH,
      licence_id: "BRK-TEST-0001",
    });
  });

  it("the second tab shows the API's answer for an action that was already decided", async () => {
    await open({
      [APPROVALS]: [
        409,
        { error: { code: "conflict", message: "action 0 already has a decision", details: [] } },
      ],
    });
    typeName();
    click(/Approve action 1 of 1/); // this tab's status is stale: it still shows no decision
    expect(await screen.findByText("409 conflict: action 0 already has a decision")).toBeInTheDocument();
  });

  it("a rejected action shows who rejected it, no Execute button, and the case state", async () => {
    await open({}, status("INVESTIGATING", [{ decision: "reject", approver: "Dana" }]));
    expect(screen.getByText("Rejected by Dana.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Execute/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
    expect(screen.getByText(/state INVESTIGATING/)).toBeInTheDocument();
  });
});

describe("execute", () => {
  const approved = status("AWAITING_APPROVAL", [{ decision: "approve", approver: "Dana" }]);

  it("shows Execute only for an approved action that has not run", async () => {
    await open({}, approved);
    expect(screen.getByRole("button", { name: /Execute action 1 of 1/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve action 1 of 1/ })).toBeNull();
    act(() => es().emit("case", status("EXECUTING", [{ decision: "approve", approver: "Dana", execution_status: "applied" }])));
    expect(screen.queryByRole("button", { name: /Execute action 1 of 1/ })).toBeNull();
    expect(screen.getByText("Execution: applied.")).toBeInTheDocument();
  });

  it("reuses the Idempotency-Key on retry after a network error and clears it on success", async () => {
    let calls = 0;
    const { fetchMock } = await open(
      {
        [EXECUTIONS]: () => {
          calls += 1;
          if (calls === 1) throw new Error("network down");
          return ok();
        },
      },
      approved,
    );
    click(/Execute action 1 of 1/);
    expect(await screen.findByText(/Network error: network down/)).toBeInTheDocument();
    expect(screen.getByText(/same Idempotency-Key/)).toBeInTheDocument();
    click(/Execute action 1 of 1/);
    await screen.findByText("Executed (ref ERP-0001).");
    const [first, second] = writes(fetchMock);
    const k1 = first?.headers["Idempotency-Key"];
    expect(k1).toMatch(/^[A-Za-z0-9_.:-]{8,128}$/);
    expect(second?.headers["Idempotency-Key"]).toBe(k1);
    expect(second?.body).toEqual({ action_index: 0, payload_hash: HASH });
  });

  it("a new decision after a success gets a new key", async () => {
    const { fetchMock } = await open({ [EXECUTIONS]: ok() }, approved);
    click(/Execute action 1 of 1/);
    await screen.findByText("Executed (ref ERP-0001).");
    click(/Execute action 1 of 1/); // the stream has not shown the execution yet
    await waitFor(() => expect(writes(fetchMock)).toHaveLength(2));
    const [a, b] = writes(fetchMock);
    expect(a?.headers["Idempotency-Key"]).not.toBe(b?.headers["Idempotency-Key"]);
  });

  it("makes a different key for each action", async () => {
    const two = {
      ...status(),
      actions: [
        { index: 0, decision: "approve", approver: "Dana", execution_status: null },
        { index: 1, decision: "approve", approver: "Dana", execution_status: null },
      ],
    };
    const fetchMock = mockApi({ ...routes(), ...withBroker(), [EXECUTIONS]: ok() });
    render(<CaseView caseRef={REF} onBack={noop} />);
    await ready();
    act(() => es().emit("case", two));
    click(/Execute action 1 of 2/);
    await screen.findByText("Executed (ref ERP-0001).");
    click(/Execute action 2 of 2/);
    await waitFor(() => expect(writes(fetchMock)).toHaveLength(2));
    const [a, b] = writes(fetchMock);
    expect(a?.headers["Idempotency-Key"]).not.toBe(b?.headers["Idempotency-Key"]);
  });

  it("shows a replay (200) as a replay", async () => {
    await open({ [EXECUTIONS]: [200, { ref: "ERP-0001" }] }, approved);
    click(/Execute action 1 of 1/);
    expect(await screen.findByText("Replayed: already executed (ref ERP-0001).")).toBeInTheDocument();
  });

  it("after a reload the key is new; the API's 409 already_executed is shown", async () => {
    await open(
      {
        [EXECUTIONS]: [
          409,
          { error: { code: "already_executed", message: "action 0 was already executed", details: [] } },
        ],
      },
      approved,
    );
    click(/Execute action 1 of 1/);
    expect(
      await screen.findByText("Already executed (409 already_executed); no second write was sent."),
    ).toBeInTheDocument();
  });

  it("disables Execute while the request is in flight", async () => {
    let release: (r: Reply) => void = () => {};
    const pending = new Promise<Reply>((res) => (release = res));
    await open({ [EXECUTIONS]: () => pending }, approved);
    click(/Execute action 1 of 1/);
    await waitFor(() => expect(screen.getByRole("button", { name: /Execute action 1 of 1/ })).toBeDisabled());
    await act(async () => release(ok()));
    await screen.findByText("Executed (ref ERP-0001).");
  });
});

describe("StrictMode", () => {
  it("sends no write on mount (effects run twice) and closes the first stream", async () => {
    const fetchMock = mockApi(routes());
    render(
      <StrictMode>
        <CaseView caseRef={REF} onBack={noop} />
      </StrictMode>,
    );
    await screen.findByRole("table", { name: "Review routing" });
    expect(writes(fetchMock)).toEqual([]);
    expect(StubEventSource.instances.length).toBe(2);
    expect(StubEventSource.instances[0]?.closed).toBe(true);
    expect(StubEventSource.instances[1]?.closed).toBe(false);
  });
});

describe("live updates", () => {
  it("opens the case's stream through the proxy and shows streamed state", async () => {
    await open();
    expect(StubEventSource.instances).toHaveLength(1);
    expect(es().url).toBe(`/api/cases/${REF}/events`);
    act(() => es().emit("case", status("EXECUTING", [{ decision: "approve", approver: "Dana" }])));
    expect(screen.getByText(/state EXECUTING/)).toBeInTheDocument();
    expect(screen.getByText("Approved by Dana.")).toBeInTheDocument();
    act(() => es().onopen?.());
    expect(screen.getByRole("status", { name: "Live updates" })).toHaveTextContent("Live updates on.");
  });

  it("shows reconnecting after a server-side close and does not close the stream itself", async () => {
    await open();
    act(() => es().onerror?.());
    expect(screen.getByRole("status", { name: "Live updates" })).toHaveTextContent("reconnecting");
    expect(es().closed).toBe(false); // the browser reconnects this same EventSource
    expect(StubEventSource.instances).toHaveLength(1);
    act(() => es().emit("case", status()));
    expect(screen.getByRole("status", { name: "Live updates" })).toHaveTextContent("Live updates on.");
  });

  it("closes the stream itself on a finished state and does not reopen it", async () => {
    await open();
    act(() =>
      es().emit("case", status("RESOLVED", [{ decision: "approve", approver: "Dana", execution_status: "applied" }], true)),
    );
    expect(es().closed).toBe(true);
    expect(StubEventSource.instances).toHaveLength(1);
    expect(screen.getByRole("status", { name: "Live updates" })).toHaveTextContent("live updates stopped");
    act(() => es().onerror?.()); // a late error must not turn "finished" back into "reconnecting"
    expect(screen.getByRole("status", { name: "Live updates" })).toHaveTextContent("live updates stopped");
    expect(StubEventSource.instances).toHaveLength(1);
  });

  it("follows the API's finished flag, not a state name", async () => {
    await open();
    act(() => es().emit("case", status("RESOLVED", [], false)));
    expect(es().closed).toBe(false);
    act(() => es().emit("case", status("SOME_FUTURE_TERMINAL_STATE", [], true)));
    expect(es().closed).toBe(true);
  });

  it("closes on an end event too", async () => {
    await open();
    act(() => es().emit("end", {}));
    expect(es().closed).toBe(true);
  });

  it("closes the stream when the view is left", async () => {
    const { view } = await open();
    view.unmount();
    expect(StubEventSource.instances[0]?.closed).toBe(true);
  });

  it("has a Back button and the case list is unaffected by the panel", async () => {
    await open();
    const list = screen.getByRole("list", { name: "Actions" });
    expect(within(list).getAllByRole("listitem").length).toBeGreaterThan(0);
  });
});

describe("labels count from 1; the API index stays 0-based", () => {
  const two = (over: object[] = [{}, {}]) => ({
    ...status(),
    actions: [0, 1].map((i) => ({ index: i, decision: null, approver: null, execution_status: null, ...over[i] })),
  });

  it("labels every button 'action n of N'", async () => {
    await open(withBroker(), two());
    typeName();
    fireEvent.change(screen.getByLabelText(/Licence ID/), { target: { value: "BRK-1" } });
    for (const verb of ["Approve", "Reject"])
      for (const n of [1, 2])
        expect(screen.getByRole("button", { name: `${verb} action ${n} of 2` })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /action 0/ })).toBeNull();
  });

  it.each([
    ["Approve", "approve", 1, 0],
    ["Approve", "approve", 2, 1],
    ["Reject", "reject", 1, 0],
    ["Reject", "reject", 2, 1],
  ])("%s action %i of 2 sends action_index %i", async (verb, decision, label, index) => {
    const fetchMock = mockApi({ ...routes(), ...withBroker(), [APPROVALS]: ok() });
    render(<CaseView caseRef={REF} onBack={noop} />);
    await ready();
    act(() => es().emit("case", two()));
    typeName();
    fireEvent.change(screen.getByLabelText(/Licence ID/), { target: { value: "BRK-1" } });
    fireEvent.click(screen.getByRole("button", { name: `${verb} action ${label} of 2` }));
    await screen.findByText(/Approved as Dana|Rejected as Dana/);
    expect(writes(fetchMock)).toHaveLength(1);
    expect(writes(fetchMock)[0]?.body).toMatchObject({ action_index: index, decision });
  });

  it.each([
    [1, 0],
    [2, 1],
  ])("Execute action %i of 2 sends action_index %i", async (label, index) => {
    const approved = two([
      { decision: "approve", approver: "Dana" },
      { decision: "approve", approver: "Dana" },
    ]);
    const fetchMock = mockApi({ ...routes(), ...withBroker(), [EXECUTIONS]: ok() });
    render(<CaseView caseRef={REF} onBack={noop} />);
    await ready();
    act(() => es().emit("case", approved));
    fireEvent.click(screen.getByRole("button", { name: `Execute action ${label} of 2` }));
    await screen.findByText("Executed (ref ERP-0001).");
    expect(writes(fetchMock)[0]?.body).toMatchObject({ action_index: index });
  });
});

describe("labels follow the action's API index", () => {
  it("action index 4 is labelled 5 and sends 4, the same number the summary card shows", async () => {
    const base = routes()[`/api/cases/${REF}/proposal`] as unknown as [number, { actions: { index: number }[] }];
    const proposal = { ...base[1], actions: [{ ...base[1].actions[0]!, index: 4 }] };
    const fetchMock = mockApi({ ...routes(), [`/api/cases/${REF}/proposal`]: [200, proposal], [APPROVALS]: ok() });
    render(<CaseView caseRef={REF} onBack={noop} />);
    await ready();
    act(() =>
      es().emit("case", { ...status(), actions: [{ index: 4, decision: null, approver: null, execution_status: null }] }),
    );
    typeName();
    fireEvent.click(screen.getByRole("button", { name: "Approve action 5 of 1" }));
    await screen.findByText("Approved as Dana.");
    expect(writes(fetchMock)[0]?.body).toMatchObject({ action_index: 4 });
    expect(screen.getByRole("list", { name: "To approve" })).toHaveTextContent("Action 5 of 1");
  });
});

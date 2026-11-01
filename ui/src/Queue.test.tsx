import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { mockApi } from "./testing";

const CASES = [
  {
    case_ref: "CASE-0002",
    container_no: "ZXOU8849202",
    state: "AWAITING_APPROVAL",
    finding_count: 3,
    created_at: "2026-10-27T10:00:00Z",
    top_severity: "critical",
    demurrage_accrued: "1250.00",
  },
  {
    case_ref: "CASE-0001",
    container_no: null,
    state: "ESCALATED",
    finding_count: 0,
    created_at: "2026-10-26T10:00:00Z",
    top_severity: null,
    demurrage_accrued: null,
  },
];

describe("queue", () => {
  it("lists the cases the API returns, in the API's order", async () => {
    const f = mockApi({ "/api/cases": [200, CASES] });
    render(<App />);
    const rows = await screen.findAllByRole("row");
    expect(rows).toHaveLength(3); // header + 2
    expect(rows[1]).toHaveTextContent("CASE-0002");
    expect(rows[1]).toHaveTextContent("AWAITING_APPROVAL");
    expect(rows[2]).toHaveTextContent("CASE-0001");
    expect(f).toHaveBeenCalledTimes(1);
    expect(f.mock.calls[0]?.[0]).toBe("/api/cases");
  });

  it("has the columns case, container, state, top severity and demurrage accrued", async () => {
    mockApi({ "/api/cases": [200, CASES] });
    render(<App />);
    await screen.findAllByRole("row");
    const heads = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(heads).toEqual(["Case", "Container", "State", "Top severity", "Demurrage accrued"]);
  });

  it("shows state and severity as badges with text, and the money string as sent", async () => {
    mockApi({ "/api/cases": [200, CASES] });
    render(<App />);
    const rows = await screen.findAllByRole("row");
    const first = rows[1]!;
    expect(within(first).getByTestId("state-badge")).toHaveTextContent("AWAITING_APPROVAL");
    expect(within(first).getByTestId("severity-badge")).toHaveTextContent("critical");
    expect(first).toHaveTextContent("1250.00");
  });

  it("says not available when the API sends no severity or amount, never a guess", async () => {
    mockApi({ "/api/cases": [200, CASES] });
    render(<App />);
    const rows = await screen.findAllByRole("row");
    const second = rows[2]!;
    expect(within(second).queryByTestId("severity-badge")).toBeNull();
    expect(within(second).getAllByText("not available")).toHaveLength(2);
  });

  it("says so when there are no cases", async () => {
    mockApi({ "/api/cases": [200, []] });
    render(<App />);
    expect(await screen.findByText("No cases yet.")).toBeInTheDocument();
  });

  it("shows the API's error message", async () => {
    mockApi({
      "/api/cases": [500, { error: { code: "internal_error", message: "internal server error", details: [] } }],
    });
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("internal server error");
  });

  it("shows an error when the network fails", async () => {
    mockApi({});
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("unmocked fetch");
  });

  it("opens a case and returns to the queue", async () => {
    mockApi({
      "/api/cases": [200, CASES],
      "/api/cases/CASE-0002": [200, CASES[0]],
      "/api/cases/CASE-0002/findings": [200, []],
      "/api/cases/CASE-0002/proposal": [
        404,
        { error: { code: "not_found", message: "no proposal", details: [] } },
      ],
      "/api/cases/CASE-0002/review": [
        200,
        { case_ref: "CASE-0002", second_reading: "not_stored", fields: [] },
      ],
    });
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "CASE-0002" }));
    expect(await screen.findByText("No proposal for this case.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back to queue" }));
    await waitFor(() => expect(screen.getByRole("table", { name: "Exception queue" })).toBeInTheDocument());
  });
});

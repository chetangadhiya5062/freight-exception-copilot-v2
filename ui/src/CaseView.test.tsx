import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CaseView } from "./CaseView";
import { INJECTION, REF, SCRIPT, routes } from "./fixtures";
import { mockApi } from "./testing";

const noop = () => {};

describe("case view", () => {
  it("shows findings with their evidence", async () => {
    mockApi(routes());
    render(<CaseView caseRef={REF} onBack={noop} />);
    expect(await screen.findByText(/HTS_MISMATCH/, { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText("Evidence: CI-88231#p1[60, 318, 150, 330]")).toBeInTheDocument();
  });

  it("keeps facts, assumptions and open questions in separate lists", async () => {
    mockApi(routes());
    render(<CaseView caseRef={REF} onBack={noop} />);
    const facts = await screen.findByRole("list", { name: "Facts" });
    expect(within(facts).getByText("Fact one")).toBeInTheDocument();
    expect(within(facts).queryByText("Assumption one")).toBeNull();
    const assumptions = screen.getByRole("list", { name: "Assumptions" });
    expect(within(assumptions).getByText("Assumption one")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Open questions" })).getByText("Question one")).toBeInTheDocument();
  });

  it("shows money exactly as the API sent it", async () => {
    mockApi(routes());
    render(<CaseView caseRef={REF} onBack={noop} />);
    const money = await screen.findByLabelText("Money");
    expect(money).toHaveTextContent("duty_usd1234.50");
    expect(money).toHaveTextContent("dd_total_usd150000.00");
    // a trailing zero would be lost by any number round trip
    expect(within(money).getByText("1234.50")).toBeInTheDocument();
    expect(screen.getByText("amount_usd: 0.10")).toBeInTheDocument();
  });

  it("shows why each field was routed, with the reason names", async () => {
    mockApi(routes());
    render(<CaseView caseRef={REF} onBack={noop} />);
    const table = await screen.findByRole("table", { name: "Review routing" });
    const rows = within(table).getAllByRole("row");
    const hts = rows.find((r) => within(r).queryByText("hts_code"));
    expect(hts).toBeDefined();
    expect(within(hts!).getByText("HTS_MISMATCH")).toBeInTheDocument();
    expect(within(hts!).getByText("ocr_missing")).toBeInTheDocument();
    expect(hts).toHaveTextContent("HTS code differs between documents");
    const unrouted = rows.find((r) => within(r).queryByText("consignee"));
    expect(unrouted).toHaveTextContent("-");
  });

  it("says when there is no proposal", async () => {
    mockApi(
      routes({
        [`/api/cases/${REF}/proposal`]: [
          404,
          { error: { code: "not_found", message: "no proposal", details: [] } },
        ],
      }),
    );
    render(<CaseView caseRef={REF} onBack={noop} />);
    expect(await screen.findByText("No proposal for this case.")).toBeInTheDocument();
  });

  it("shows an error when a call fails", async () => {
    mockApi(
      routes({
        [`/api/cases/${REF}/review`]: [
          500,
          { error: { code: "internal_error", message: "internal server error", details: [] } },
        ],
      }),
    );
    render(<CaseView caseRef={REF} onBack={noop} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("internal server error");
  });

  it("renders document and tool text as literal text (rule 7)", async () => {
    mockApi(routes());
    const { container } = render(<CaseView caseRef={REF} onBack={noop} />);
    await screen.findByRole("table", { name: "Review routing" });
    // a field value with an HTML script tag: shown as characters, not run or parsed
    expect(screen.getByText(SCRIPT, { selector: "td" })).toBeInTheDocument();
    expect(screen.getByText(`note: ${SCRIPT}`)).toBeInTheDocument();
    // an instruction-like finding message: shown as text, nothing acts on it
    expect(screen.getByText(new RegExp(INJECTION))).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(document.querySelector("script")).toBeNull();
  });
});

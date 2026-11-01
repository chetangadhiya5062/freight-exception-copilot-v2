import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CaseView } from "./CaseView";
import { REF, SCRIPT, routes } from "./fixtures";
import { mockApi } from "./testing";
import type { Route } from "./testing";

const noop = () => {};
const REVIEW = `/api/cases/${REF}/review`;
const FRAME = { width: 612, height: 792, origin: "top-left", units: "stored bbox units" };

async function open(over: Record<string, Route> = {}) {
  mockApi({ ...routes(), ...over });
  const view = render(<CaseView caseRef={REF} onBack={noop} />);
  await screen.findByRole("img", { name: /Page 1 of/ }).catch(() => null);
  await screen.findByRole("heading", { name: "Findings" });
  return view;
}

const group = (container: HTMLElement, field: string) =>
  container.querySelector(`g[data-field="${field}"]`) as SVGGElement;
const rect = (g: SVGGElement) => g.querySelector("rect") as SVGRectElement;

describe("evidence highlights", () => {
  it("draws the page in the API's frame and states the coordinate space", async () => {
    const { container } = await open();
    const svg = await screen.findByRole("img", { name: "Page 1 of CI-88231" });
    expect(svg.getAttribute("viewBox")).toBe("0 0 612 792");
    expect(container.querySelectorAll("g[data-field]")).toHaveLength(3);
    expect(
      screen.getByText(/stored bbox units, origin top-left, page 612 x 792/),
    ).toBeInTheDocument();
  });

  it("highlights the box of a review row, with the API's numbers as sent", async () => {
    const { container } = await open();
    expect(group(container, "hts_code").getAttribute("data-selected")).toBe("false");
    fireEvent.click(await screen.findByRole("button", { name: "Show hts_code box" }));
    const g = group(container, "hts_code");
    expect(g.getAttribute("data-selected")).toBe("true");
    const r = rect(g);
    // bbox [60, 318, 150, 330] -> x, y, width, height
    expect([r.getAttribute("x"), r.getAttribute("y")]).toEqual(["60", "318"]);
    expect([r.getAttribute("width"), r.getAttribute("height")]).toEqual(["90", "12"]);
    expect(group(container, "consignee").getAttribute("data-selected")).toBe("false");
  });

  it("highlights the box of a finding's evidence", async () => {
    const { container } = await open();
    fireEvent.click(await screen.findByRole("button", { name: "Show box CI-88231#p1[60, 318, 150, 330]" }));
    expect(group(container, "hts_code").getAttribute("data-selected")).toBe("true");
  });

  it("a finding with only a tool reference has no box to show", async () => {
    await open();
    // the message is on the summary card and in the findings list; this only waits for the load
    await screen.findAllByText("Read with low confidence", { exact: false });
    expect(screen.getAllByRole("button", { name: /^Show box / })).toHaveLength(1);
    expect(screen.getByText("Evidence: tool:extract:CI-88231#p1/consignee")).toBeInTheDocument();
  });

  it("shows another document's page when its box is chosen", async () => {
    const base = routes()[REVIEW] as unknown as [number, { fields: object[] }];
    const { container } = await open({
      [REVIEW]: [
        200,
        {
          ...base[1],
          fields: [
            ...base[1].fields,
            {
              doc_ref: "PL-88231",
              doc_type: "packing_list",
              field: "quantity",
              value: "40",
              page: 1,
              bbox: [300, 280, 330, 294],
              reasons: [],
            },
          ],
        },
      ],
    });
    expect(group(container, "quantity")).toBeNull(); // the first document's page only
    fireEvent.click(await screen.findByRole("button", { name: "Show quantity box" }));
    expect(await screen.findByRole("img", { name: "Page 1 of PL-88231" })).toBeInTheDocument();
    expect(group(container, "quantity")).not.toBeNull();
    expect(group(container, "consignee")).toBeNull(); // the invoice's boxes are gone
  });

  it("renders a field value in the page as literal text (rule 7)", async () => {
    const { container } = await open();
    const t = group(container, "consignee").querySelector("text");
    expect(t?.textContent).toBe(SCRIPT);
    expect(container.querySelector("script")).toBeNull();
  });

  it("says a field is not stored when it has no box, and offers no button", async () => {
    const base = routes()[REVIEW] as unknown as [number, { fields: object[] }];
    await open({
      [REVIEW]: [
        200,
        {
          ...base[1],
          fields: [
            ...base[1].fields,
            {
              doc_ref: "CI-88231",
              doc_type: "commercial_invoice",
              field: "quantity",
              value: null,
              page: null,
              bbox: null,
              reasons: ["ocr_missing"],
            },
          ],
        },
      ],
    });
    const row = (await screen.findByText("quantity", { selector: "td" })).closest("tr")!;
    expect(within(row).getByText("not stored")).toBeInTheDocument();
    expect(within(row).queryByRole("button")).toBeNull();
  });

  it("says so when a case has no stored review fields", async () => {
    const { container } = await open({
      [REVIEW]: [200, { case_ref: REF, page_frame: FRAME, second_reading: "not_stored", fields: [] }],
    });
    expect(await screen.findByText("No stored review fields for this case.")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Review routing" })).toBeNull();
    expect(container.querySelector("svg")).toBeNull();
  });
});

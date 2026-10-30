import type { Box, PageFrame, ReviewField } from "./api";

const same = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => v === b[i]);

export const isSelected = (sel: Box | null, doc: string, page: number, bbox: number[]) =>
  sel !== null && sel.doc_ref === doc && sel.page === page && same(sel.bbox, bbox);

/**
 * One page of the case's documents, drawn from the API's structured boxes: no page image exists
 * for live cases (ADR-041). The SVG's own coordinate system is the API's page frame (origin
 * top-left, the stored boxes' units), so a box is drawn at its numbers as sent. Values are text
 * children, never markup (rule 7).
 */
export function PageView({
  frame,
  fields,
  selected,
}: {
  frame: PageFrame;
  fields: ReviewField[];
  selected: Box | null;
}) {
  const boxed = fields.filter((f) => f.bbox !== null && f.page !== null);
  const first = boxed[0];
  const doc = selected?.doc_ref ?? first?.doc_ref;
  const page = selected?.page ?? first?.page;
  const onPage = boxed.filter((f) => f.doc_ref === doc && f.page === page);
  return (
    <figure>
      <svg
        viewBox={`0 0 ${frame.width} ${frame.height}`}
        role="img"
        aria-label={`Page ${page} of ${doc}`}
        style={{ maxWidth: "32rem", border: "1px solid #888" }}
      >
        <rect x={0} y={0} width={frame.width} height={frame.height} fill="#fff" />
        {onPage.map((f) => {
          const [x0, y0, x1, y1] = f.bbox as [number, number, number, number];
          const on = isSelected(selected, f.doc_ref, f.page as number, f.bbox as number[]);
          return (
            <g key={f.field} data-field={f.field} data-selected={on}>
              <rect
                x={x0}
                y={y0}
                width={x1 - x0}
                height={y1 - y0}
                fill={on ? "#ffe066" : "none"}
                fillOpacity={0.6}
                stroke={on ? "#c00" : "#999"}
                strokeWidth={on ? 2 : 0.5}
              />
              <text x={x0} y={y1 - 2} fontSize={8}>
                {typeof f.value === "string" ? f.value : JSON.stringify(f.value)}
              </text>
            </g>
          );
        })}
      </svg>
      <figcaption>
        {doc} page {page}. Coordinates: {frame.units}, origin {frame.origin}, page {frame.width} x{" "}
        {frame.height}.
      </figcaption>
    </figure>
  );
}

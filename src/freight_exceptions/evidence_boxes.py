"""Evidence references -> boxes, for the case view (M16.2, ADR-041).

A finding cites `doc#p1[x0, y0, x1, y1]` (models.Evidence.ref). Here each reference is compared
for equality with the reference built from every stored field; it is never parsed. A reference
that matches nothing (a tool reference, or a box that is not stored) gets no box."""

from __future__ import annotations

from typing import Any


def evidence_boxes(evidence: list[str], pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    known: dict[str, dict[str, Any]] = {}
    for p in pages:
        for f in p["fields"].values():
            bbox = list(f["bbox"])
            ref = f"{p['doc_id']}#p{f['page']}{bbox}"
            known[ref] = {"ref": ref, "doc_ref": p["doc_id"], "page": f["page"], "bbox": bbox}
    return [{**known[r], "bbox": list(known[r]["bbox"])} for r in evidence if r in known]

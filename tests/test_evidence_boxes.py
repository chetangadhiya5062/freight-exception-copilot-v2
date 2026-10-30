"""M16.2: evidence references resolved to boxes by equality with the stored fields (ADR-041).
Nothing here parses a reference: a reference either equals one built from a stored field or it
gets no box."""

from freight_exceptions.evidence_boxes import evidence_boxes

PAGES = [
    {
        "doc_id": "CI-1",
        "doc_type": "commercial_invoice",
        "fields": {
            "hts_code": {"value": "x", "page": 1, "bbox": [60, 318, 150, 330], "confidence": 0.9},
            "consignee": {"value": "y", "page": 2, "bbox": [1, 2, 3, 4], "confidence": 0.9},
        },
    }
]


def test_a_stored_box_reference_gets_its_box():
    assert evidence_boxes(["CI-1#p1[60, 318, 150, 330]"], PAGES) == [
        {
            "ref": "CI-1#p1[60, 318, 150, 330]",
            "doc_ref": "CI-1",
            "page": 1,
            "bbox": [60, 318, 150, 330],
        }
    ]


def test_order_follows_the_evidence_and_unknown_refs_are_skipped():
    refs = ["CI-1#p2[1, 2, 3, 4]", "CI-1#p1[9, 9, 9, 9]", "CI-1#p1[60, 318, 150, 330]"]
    assert [b["ref"] for b in evidence_boxes(refs, PAGES)] == [refs[0], refs[2]]


def test_a_tool_reference_has_no_box():
    assert evidence_boxes(["tool:extract:CI-1#p1/hts_code", "tool:tms:evt-1"], PAGES) == []


def test_a_near_miss_is_not_parsed_into_a_box():
    for ref in [
        "CI-1#p1[60,318,150,330]",
        " CI-1#p1[60, 318, 150, 330]",
        "CI-1#p1[60, 318, 150, 330] ",
    ]:
        assert evidence_boxes([ref], PAGES) == []


def test_the_returned_bbox_is_a_copy():
    out = evidence_boxes(["CI-1#p1[60, 318, 150, 330]"], PAGES)
    out[0]["bbox"].append(0)
    assert PAGES[0]["fields"]["hts_code"]["bbox"] == [60, 318, 150, 330]

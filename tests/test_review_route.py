"""R7 review routing (D36, ADR-039): a field goes to review when Tesseract reads another
normalised value, when there is no OCR value, or when a cross-document check on it fails."""

import pytest

from freight_exceptions.extract import FIELDS
from freight_exceptions.review_route import ocr_reason, route

GOOD = {
    "commercial_invoice": {
        "consignee": "Example Importer 1 LLC",
        "container_no": "ZXSU6289844",
        "country_of_origin": "TH",
        "gross_weight_kg": "2479",
        "hts_code": "8471.50.0150",
        "quantity": "48",
        "total_value_usd": "397256.64",
    },
    "packing_list": {
        "container_no": "ZXSU6289844",
        "gross_weight_kg": "2479",
        "net_weight_kg": "2304",
        "quantity": "48",
    },
    "house_bl": {
        "consignee": "Example Importer 1 LLC",
        "container_no": "ZXSU6289844",
        "country_of_origin": "TH",
        "gross_weight_kg": "2479",
        "quantity": "48",
    },
    "entry_summary_draft": {
        "consignee": "Example Importer 1 LLC",
        "container_no": "ZXSU6289844",
        "country_of_origin": "TH",
        "hts_code": "8471500150",
        "total_value_usd": "397256.64",
    },
}


def pg(doc_type, changes=None, conf="0.9", valid=True):
    values = {**GOOD[doc_type], **(changes or {})}
    fields = {}
    if valid:
        fields = {
            f: {"value": values[f], "page": 1, "confidence": conf, "bbox": [1, 2, 30, 40]}
            for f in FIELDS[doc_type]
        }
    return {"doc_id": f"b:{doc_type}", "doc_type": doc_type, "valid": valid, "fields": fields}


def bundle(changes=None, types=tuple(GOOD), conf="0.9"):
    changes = changes or {}
    return [pg(t, changes.get(t), conf) for t in types]


def test_the_good_bundle_routes_nothing():
    assert route(bundle(), bundle()) == {}


@pytest.mark.parametrize(
    "field, vlm, ocr",
    [
        ("container_no", "ZXSU6289844", "zxsu6 289844"),
        ("hts_code", "8471.50.0150", "8471.50. 0150"),
        ("gross_weight_kg", "2479", "2,479"),
        ("total_value_usd", "397256.64", "$397,256.64"),
        ("total_value_usd", "397256.64", "USD 397256.640"),
        ("consignee", "Example Importer 1 LLC", " Example  Importer 1\nLLC"),
    ],
)
def test_the_e1_normaliser_decides_agreement(field, vlm, ocr):
    assert ocr_reason(field, vlm, ocr) is None


@pytest.mark.parametrize(
    "field, vlm, ocr",
    [
        ("container_no", "ZXSU6289844", "ZXSU6289841"),
        ("consignee", "Example Importer 1 LLC", "EXAMPLE IMPORTER 1 LLC"),  # case is kept
        ("hts_code", "8471.50.0150", "8471500150"),  # dots are kept
        ("quantity", "48", "49"),
        ("total_value_usd", "397256.64", "397256.65"),
    ],
)
def test_a_different_normalised_value_disagrees(field, vlm, ocr):
    assert ocr_reason(field, vlm, ocr) == "ocr_disagrees"


@pytest.mark.parametrize("ocr", [None, "", "   ", "\n"])
def test_no_ocr_value_is_ocr_missing(ocr):
    assert ocr_reason("quantity", "48", ocr) == "ocr_missing"


def test_no_vlm_value_is_vlm_missing():
    assert ocr_reason("quantity", None, "48") == "vlm_missing"
    assert ocr_reason("quantity", None, None) == "vlm_missing"


def test_one_disagreeing_field_is_routed_alone():
    ocr = bundle({"packing_list": {"net_weight_kg": "2340"}})
    assert route(bundle(), ocr) == {("packing_list", "net_weight_kg"): ["ocr_disagrees"]}


def test_a_missing_ocr_page_routes_every_field_of_that_document():
    ocr = bundle(types=("commercial_invoice", "packing_list", "house_bl"))
    got = route(bundle(), ocr)
    assert got == {
        ("entry_summary_draft", f): ["ocr_missing"] for f in FIELDS["entry_summary_draft"]
    }


def test_a_failed_ocr_page_routes_every_field_of_that_document():
    ocr = [pg("packing_list", valid=False)] + bundle(types=("commercial_invoice",))
    got = route(bundle(types=("commercial_invoice", "packing_list")), ocr)
    assert got == {("packing_list", f): ["ocr_missing"] for f in FIELDS["packing_list"]}


def test_a_failed_vlm_page_routes_every_field_as_vlm_missing():
    vlm = [pg("packing_list", valid=False)]
    got = route(vlm, [pg("packing_list")])
    assert got == {("packing_list", f): ["vlm_missing"] for f in FIELDS["packing_list"]}


def test_a_null_vlm_field_does_not_break_the_checks():
    vlm = bundle({"packing_list": {"quantity": None}})
    got = route(vlm, bundle())
    assert got == {("packing_list", "quantity"): ["vlm_missing"]}


@pytest.mark.parametrize(
    "rule, field, changes, routed",
    [
        (
            "CONTAINER_MISMATCH",
            "container_no",
            {"house_bl": {"container_no": "ZXSU6289855"}},
            ["commercial_invoice", "packing_list", "house_bl", "entry_summary_draft"],
        ),
        (
            "QUANTITY_MISMATCH",
            "quantity",
            {"packing_list": {"quantity": "47"}},
            ["commercial_invoice", "packing_list", "house_bl"],
        ),
        (
            "HTS_MISMATCH",
            "hts_code",
            {"entry_summary_draft": {"hts_code": "8517.62.0090"}},
            ["commercial_invoice", "entry_summary_draft"],
        ),
        (
            "VALUE_MISMATCH",
            "total_value_usd",
            {"entry_summary_draft": {"total_value_usd": "400000.00"}},
            ["commercial_invoice", "entry_summary_draft"],
        ),
        (
            "ORIGIN_MISMATCH",
            "country_of_origin",
            {"house_bl": {"country_of_origin": "CN"}},
            ["commercial_invoice", "house_bl", "entry_summary_draft"],
        ),
        (
            "CONSIGNEE_MISMATCH",
            "consignee",
            {"entry_summary_draft": {"consignee": "Other Buyer 7 LLC"}},
            ["commercial_invoice", "house_bl", "entry_summary_draft"],
        ),
    ],
)
def test_each_failing_check_routes_its_field_on_the_documents_it_compares(
    rule, field, changes, routed
):
    # the OCR run reads the same values as the VLM run, so only the check can route
    vlm = bundle(changes)
    got = route(vlm, bundle(changes))
    assert got == {(t, field): [rule] for t in routed}


def test_weight_variance_routes_the_two_weights_it_compared():
    changes = {"commercial_invoice": {"gross_weight_kg": "3000"}}
    got = route(bundle(changes), bundle(changes))
    assert got == {
        ("packing_list", "gross_weight_kg"): ["WEIGHT_VARIANCE"],
        ("commercial_invoice", "gross_weight_kg"): ["WEIGHT_VARIANCE"],
    }


def test_a_weight_inside_the_tolerance_routes_nothing():
    changes = {"commercial_invoice": {"gross_weight_kg": "2480"}}
    assert route(bundle(changes), bundle(changes)) == {}


def test_an_unreadable_number_routes_only_the_unreadable_field():
    changes = {"packing_list": {"quantity": "4S"}}
    got = route(bundle(changes), bundle(changes))
    assert got == {("packing_list", "quantity"): ["UNREADABLE_NUMBER"]}


def test_an_unreadable_weight_is_found_by_its_label():
    changes = {"house_bl": {"gross_weight_kg": "24 79 kg"}}
    got = route(bundle(changes), bundle(changes))
    assert got == {("house_bl", "gross_weight_kg"): ["UNREADABLE_NUMBER"]}


def test_a_check_routes_only_its_own_field():
    changes = {"packing_list": {"quantity": "47"}}
    got = route(bundle(changes), bundle(changes))
    assert {field for _, field in got} == {"quantity"}


def test_a_bad_check_digit_alone_is_not_a_cross_document_failure():
    bad = {t: {"container_no": "ZXSU6289845"} for t in GOOD}
    assert route(bundle(bad), bundle(bad)) == {}


def test_low_confidence_and_missing_box_alone_do_not_route():
    vlm = bundle(conf="0.1")
    for p in vlm:
        for f in p["fields"].values():
            f.pop("bbox")
    assert route(vlm, bundle()) == {}


def test_reasons_add_up_per_field_and_are_sorted():
    changes = {"packing_list": {"quantity": "47"}}
    ocr = bundle({"packing_list": {"quantity": "46"}})
    got = route(bundle(changes), ocr)
    assert got[("packing_list", "quantity")] == ["QUANTITY_MISMATCH", "ocr_disagrees"]
    assert got[("commercial_invoice", "quantity")] == ["QUANTITY_MISMATCH"]


def test_checks_run_on_the_vlm_values_not_the_ocr_values():
    ocr = bundle({"packing_list": {"quantity": "47"}})
    got = route(bundle(), ocr)
    assert got == {("packing_list", "quantity"): ["ocr_disagrees"]}


def test_routing_is_the_same_for_any_page_order():
    changes = {"packing_list": {"quantity": "47"}}
    a = route(bundle(changes), bundle())
    b = route(list(reversed(bundle(changes))), list(reversed(bundle())))
    assert a == b


def test_a_failed_vlm_page_never_feeds_the_checks():
    bad = pg("packing_list", {"quantity": "47"})
    bad["valid"] = False  # an error page that still carries leftover fields
    vlm = [pg("commercial_invoice"), bad, pg("house_bl")]
    got = route(vlm, [pg("commercial_invoice"), pg("packing_list"), pg("house_bl")])
    assert got == {("packing_list", f): ["vlm_missing"] for f in FIELDS["packing_list"]}


def test_a_failed_ocr_page_is_missing_even_when_it_carries_fields():
    bad = pg("packing_list")
    bad["valid"] = False
    got = route([pg("packing_list")], [bad])
    assert got == {("packing_list", f): ["ocr_missing"] for f in FIELDS["packing_list"]}


def test_a_rule_that_fires_twice_on_one_field_is_listed_once():
    changes = {
        "packing_list": {"gross_weight_kg": "1000"},
        "commercial_invoice": {"gross_weight_kg": "2000"},
        "house_bl": {"gross_weight_kg": "3000"},
    }
    got = route(bundle(changes), bundle(changes))
    assert got[("packing_list", "gross_weight_kg")] == ["WEIGHT_VARIANCE"]

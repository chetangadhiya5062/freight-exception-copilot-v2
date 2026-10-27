"""R7 report: hand-computed numbers on a one-bundle run, refusals, byte-stable output."""

import json
from decimal import Decimal

import pytest

from freight_exceptions import r7
from freight_exceptions.e1 import E1Error
from tests.test_e1 import GOLD, SECRET, make_rendered, page, write_run

CI, PL = "01_commercial_invoice", "02_packing_list"


def hand(tmp_path):
    """One bundle, 11 printed fields (CI 7, PL 4).

    VLM: CI quantity 47 (wrong, gold 48), all else right.
    OCR: CI consignee differs (VLM right), CI quantity 47 with confidence 0.4 (agrees with
    the wrong VLM value), PL net weight not read, container spaced (agrees after normalising).
    Routed: CI consignee (ocr_disagrees), CI and PL quantity (QUANTITY_MISMATCH), PL net weight
    (ocr_missing) = 4 of 11. The one VLM error is caught by the check alone."""
    rendered = make_rendered(tmp_path / "rendered", [1])
    vlm = write_run(
        tmp_path / "vlm",
        [1],
        pages={
            (1, CI): page(
                "commercial_invoice", values={**gold("commercial_invoice"), "quantity": "47"}
            )
        },
    )
    ocr_ci = {
        **gold("commercial_invoice"),
        "consignee": "Example Importer 1 LTD",
        "quantity": "47",
        "container_no": "ZXSU6 289844",
    }
    ocr_pl = {**gold("packing_list"), "net_weight_kg": None}
    ocr = write_run(
        tmp_path / "ocr",
        [1],
        pages={
            (1, CI): page("commercial_invoice", values=ocr_ci, conf={"quantity": "0.4"}),
            (1, PL): page("packing_list", values=ocr_pl),
        },
    )
    return rendered, vlm, ocr


def gold(doc_type):
    from freight_exceptions.extract import FIELDS

    return {f: GOLD[f] for f in FIELDS[doc_type]}


def truth_dir(root, injected):
    """Per-bundle ground_truth.json holding only what the report reads: the injected list."""
    folder = root / "bundle_0001"
    folder.mkdir(parents=True)
    (folder / "ground_truth.json").write_text(json.dumps({"injected": injected}))
    return root


INJECTED = [{"type": "QUANTITY_CHANGED", "doc": "packing_list", "field": "quantity"}]


def result(tmp_path, m08=None, injected=INJECTED):
    rendered, vlm, ocr = hand(tmp_path)
    truth = truth_dir(tmp_path / "truth", injected)
    return r7.build(vlm, ocr, rendered, [1], m08=m08, truth=truth)


def test_headline_numbers(tmp_path):
    out = result(tmp_path)
    assert out["split"]["fields"] == 11
    assert out["vlm_errors"] == 1
    p = out["primary"]
    assert (p["routed"], p["share"], p["caught"]) == (4, "0.364", 1)
    assert (p["accepted"], p["accepted_correct"], p["accepted_accuracy"]) == (7, 7, "1.000")


def test_secondary_line_does_not_route_missing_ocr(tmp_path):
    s = result(tmp_path)["secondary_missing_does_not_route"]
    assert (s["routed"], s["share"], s["caught"]) == (3, "0.273", 1)
    assert (s["accepted"], s["accepted_correct"], s["accepted_accuracy"]) == (8, 8, "1.000")


def test_split_per_reason_routes_by_that_reason_alone(tmp_path):
    by = result(tmp_path)["by_reason"]
    assert set(by) == {"QUANTITY_MISMATCH", "ocr_disagrees", "ocr_missing"}
    q = by["QUANTITY_MISMATCH"]
    assert (q["routed"], q["share"], q["caught"]) == (2, "0.182", 1)
    assert (q["accepted"], q["accepted_correct"], q["accepted_accuracy"]) == (9, 9, "1.000")
    d = by["ocr_disagrees"]
    assert (d["routed"], d["caught"]) == (1, 0)
    assert (d["accepted"], d["accepted_correct"], d["accepted_accuracy"]) == (10, 9, "0.900")
    assert by["ocr_missing"]["routed"] == 1 and by["ocr_missing"]["caught"] == 0


def test_tesseract_confidence_baseline_routes_the_vlm_field_by_ocr_confidence(tmp_path):
    rows = {r["threshold"]: r for r in result(tmp_path)["tesseract_confidence"]}
    assert list(rows) == ["0.5", "0.8", "0.9", "0.95"]
    for t in ("0.5", "0.8", "0.9"):  # the unread net weight and the 0.4 quantity
        r = rows[t]
        assert (r["routed"], r["caught"], r["accepted"], r["accepted_correct"]) == (2, 1, 9, 9)
    last = rows["0.95"]  # every confidence is 0.9 or 0.4, so everything is routed
    assert (last["routed"], last["share"], last["caught"]) == (11, "1.000", 1)
    assert (last["accepted"], last["accepted_accuracy"]) == (0, None)


def test_m08_confidence_routing_is_quoted_not_recomputed(tmp_path):
    m08 = {
        "baseline": {"routing": [{"threshold": "0.9", "review": 5}]},
        "candidate": {"routing": [{"threshold": "0.9", "review": 0}]},
    }
    out = result(tmp_path, m08=m08)
    assert out["m08_confidence_routing"] == {
        "baseline_tesseract": m08["baseline"]["routing"],
        "candidate_vlm": m08["candidate"]["routing"],
    }
    assert result(tmp_path / "again")["m08_confidence_routing"] is None


def test_every_vlm_error_is_listed_with_its_reasons_and_both_values(tmp_path):
    errors = result(tmp_path)["errors"]
    assert errors == [
        {
            "bundle": 1,
            "doc_type": "commercial_invoice",
            "field": "quantity",
            "vlm_value": "47",
            "ocr_value": "47",
            "reasons": ["QUANTITY_MISMATCH"],
            "caught": True,
            "caught_by": "reconciliation_only_injected_bundle",
            "injected_bundle": True,
        }
    ]


def test_an_error_nothing_routes_is_listed_as_not_caught(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [1])
    wrong = page("packing_list", values={**gold("packing_list"), "net_weight_kg": "2305"})
    both = {(1, PL): wrong}
    vlm = write_run(tmp_path / "vlm", [1], pages=both)
    ocr = write_run(tmp_path / "ocr", [1], pages=both)
    out = r7.build(vlm, ocr, rendered, [1], truth=truth_dir(tmp_path / "truth", []))
    assert out["primary"]["caught"] == 0 and out["primary"]["routed"] == 0
    assert out["primary"]["accepted_accuracy"] == "0.909"
    assert [(e["field"], e["reasons"], e["caught"], e["caught_by"]) for e in out["errors"]] == [
        ("net_weight_kg", [], False, "not_caught")
    ]
    assert out["caught_split"]["not_caught"] == 1


def test_headline_is_the_ocr_signal_alone(tmp_path):
    out = result(tmp_path)
    o = out[
        "ocr_signals"
    ]  # consignee (disagrees) and net weight (missing), no VLM error among them
    assert (o["routed"], o["share"], o["caught"]) == (2, "0.182", 0)
    assert (o["accepted"], o["accepted_correct"], o["accepted_accuracy"]) == (9, 8, "0.889")
    assert out["primary"]["caught"] == 1  # any signal, reported next to the headline


def test_caught_split_separates_ocr_from_reconciliation_by_injected_bundle(tmp_path):
    injected = result(tmp_path / "a")["caught_split"]
    assert injected == {
        "ocr_signals": 0,
        "reconciliation_only_injected_bundle": 1,
        "reconciliation_only_clean_bundle": 0,
        "not_caught": 0,
    }
    clean = result(tmp_path / "b", injected=[])["caught_split"]
    assert clean["reconciliation_only_clean_bundle"] == 1
    assert clean["reconciliation_only_injected_bundle"] == 0


def test_an_error_that_ocr_also_flags_counts_as_ocr_caught_even_in_an_injected_bundle(tmp_path):
    rendered = make_rendered(tmp_path / "rendered", [1])
    wrong = {**gold("packing_list"), "net_weight_kg": "2305"}
    vlm = write_run(tmp_path / "vlm", [1], pages={(1, PL): page("packing_list", values=wrong)})
    ocr_values = {**gold("packing_list"), "net_weight_kg": None}
    ocr = write_run(tmp_path / "ocr", [1], pages={(1, PL): page("packing_list", values=ocr_values)})
    truth = truth_dir(tmp_path / "truth", INJECTED)
    out = r7.build(vlm, ocr, rendered, [1], truth=truth)
    assert out["caught_split"]["ocr_signals"] == 1
    assert out["errors"][0]["caught_by"] == "ocr_signals"


def test_missing_ground_truth_is_refused(tmp_path):
    rendered, vlm, ocr = hand(tmp_path)
    with pytest.raises(E1Error, match="ground_truth"):
        r7.build(vlm, ocr, rendered, [1], truth=tmp_path / "no_truth")


def test_ratios_are_decimal_strings_and_there_are_no_floats(tmp_path):
    def no_float(text):
        raise AssertionError(f"float in results: {text}")

    out = result(tmp_path)
    json.loads(json.dumps(out), parse_float=no_float)
    assert Decimal(out["primary"]["share"]) == Decimal("0.364")


def test_a_missing_page_is_refused(tmp_path):
    rendered, vlm, ocr = hand(tmp_path)
    (ocr / "bundle_0001" / f"{PL}.json").unlink()
    with pytest.raises(E1Error, match="missing"):
        r7.build(vlm, ocr, rendered, [1], truth=truth_dir(tmp_path / "truth", []))


def test_cli_writes_byte_stable_results(tmp_path, monkeypatch):
    rendered, vlm, ocr = hand(tmp_path)
    monkeypatch.setattr(r7, "BUNDLES", [1])
    args = ["report", "--vlm", str(vlm), "--ocr", str(ocr), "--rendered", str(rendered)]
    args += ["--m08", str(tmp_path / "no_such_m08.json")]
    args += ["--truth", str(truth_dir(tmp_path / "truth", INJECTED))]
    assert r7.main(args + ["--out", str(tmp_path / "a")]) == 0
    assert r7.main(args + ["--out", str(tmp_path / "b")]) == 0
    for name in ("r7_review_routing.json", "r7_review_routing.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    md = (tmp_path / "a" / "r7_review_routing.md").read_text()
    assert "## Facts" in md and "## Assumptions and limits" in md
    assert SECRET not in md
    assert "ocr_missing" in md and "QUANTITY_MISMATCH" in md
    assert "no separate held-out set" in md and "optimistic" in md
    assert "injected" in md


def test_cli_refuses_a_run_that_is_not_the_test_split(tmp_path, monkeypatch, capsys):
    rendered, vlm, ocr = hand(tmp_path)
    monkeypatch.setattr(r7, "BUNDLES", [1])
    (vlm / "run_config.json").write_text(json.dumps({"split": "dev", "max_side": 0}))
    args = ["report", "--vlm", str(vlm), "--ocr", str(ocr), "--rendered", str(rendered)]
    assert r7.main(args + ["--out", str(tmp_path / "o")]) == 2
    assert "test-split" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()


def test_cli_refuses_a_run_of_other_bundles(tmp_path, monkeypatch, capsys):
    rendered, vlm, ocr = hand(tmp_path)
    monkeypatch.setattr(r7, "BUNDLES", [1, 2])
    args = ["report", "--vlm", str(vlm), "--ocr", str(ocr), "--rendered", str(rendered)]
    assert r7.main(args + ["--out", str(tmp_path / "o")]) == 2
    assert "bundles" in capsys.readouterr().out

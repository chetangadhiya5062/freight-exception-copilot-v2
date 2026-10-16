"""Reconciliation scoring: label mapping, hand-computed metrics, and the 200-bundle run."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from freight_exceptions.score import (
    RESULTS_STEM,
    dd_labels,
    expected_labels,
    main,
    metrics,
    ratio,
    score_dataset,
    write_results,
)
from freight_exceptions.synth import ERROR_TYPES, NEGATIVE_CONTROLS, generate

ROOT = Path(__file__).resolve().parent.parent
COMMITTED_HASH = ROOT / "data" / "synthetic" / "v1.sha256"
COMMITTED_RESULTS = ROOT / "results" / f"{RESULTS_STEM}.json"


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("score") / "v1"
    generate(d, seed=42, count=200)
    return d


@pytest.fixture(scope="module")
def report(out, data_dir) -> dict:
    return score_dataset(out, data_dir / "rates.json", data_dir / "tariff_tree_subset.json")


# ------------------------------------------------------------------ units


@pytest.mark.parametrize(
    "tp,fp,want",
    [(0, 0, None), (1, 0, "1.000"), (2, 1, "0.667"), (1, 2, "0.333"), (0, 5, "0.000")],
)
def test_ratio(tp, fp, want):
    got = ratio(tp, tp + fp)
    assert got == (None if want is None else Decimal(want))


@pytest.mark.parametrize(
    "defect,label",
    [
        ("Missing required content: Statement that the charges are consistent", "MISSING_CONTENT"),
        ("Issued 41 days after last charge (limit 30)", "LATE_ISSUE"),
        ("Invoice applies 3 free days; contract gives 4", "FREE_TIME_MISMATCH"),
        ("Billed USD 10.00 but contract gives USD 20.00 (last free day x)", "AMOUNT_MISMATCH"),
        ("Charges start on 2026-09-02, still within free time", "CHARGE_START_IN_FREE_TIME"),
    ],
)
def test_dd_labels(defect, label):
    assert dd_labels([defect]) == {label}


def test_dd_labels_unknown_defect_raises():
    with pytest.raises(ValueError):
        dd_labels(["Something new"])


def test_expected_labels():
    t = {
        "expected_findings": ["WEIGHT_VARIANCE"],
        "expected_dd_defects": ["LATE_ISSUE"],
        "expected_state": "WAITING_DOCS",
    }
    assert expected_labels(t) == {"WEIGHT_VARIANCE", "LATE_ISSUE", "WAITING_DOCS"}


def _row(bundle, error, control, expected, predicted):
    return {
        "bundle": bundle,
        "error": error,
        "control": control,
        "expected": sorted(expected),
        "predicted": sorted(predicted),
    }


def test_metrics_hand_computed():
    rows = [
        _row("b1", "QUANTITY_CHANGED", None, {"QUANTITY_MISMATCH"}, {"QUANTITY_MISMATCH"}),
        _row("b2", "QUANTITY_CHANGED", None, {"QUANTITY_MISMATCH"}, set()),
        _row("b3", None, None, set(), {"QUANTITY_MISMATCH"}),
        _row("b4", None, "CONSIGNEE_FORMAT", set(), {"CONSIGNEE_MISMATCH"}),
        _row("b5", None, "CONTAINER_SPACED", set(), set()),
    ]
    m = metrics(rows)
    q = m["per_error_type"]["QUANTITY_CHANGED"]
    assert (q["bundles"], q["tp"], q["fp"], q["fn"]) == (2, 1, 1, 1)
    assert q["precision"] == "0.500" and q["recall"] == "0.500"
    w = m["per_error_type"]["WEIGHT_TRANSPOSED"]
    assert (w["tp"], w["fp"], w["fn"], w["precision"], w["recall"]) == (0, 0, 0, None, None)
    assert m["overall"] == {
        "tp": 1,
        "fp": 2,
        "fn": 1,
        "precision": "0.333",
        "recall": "0.500",
        "f1": "0.400",
    }
    nc = m["negative_controls"]
    assert nc["CONSIGNEE_FORMAT"] == {"bundles": 1, "false_alarms": 1}
    assert nc["CONTAINER_SPACED"] == {"bundles": 1, "false_alarms": 0}
    assert m["clean_bundles_with_false_alarm"] == 2
    assert m["unexpected_labels"] == {"CONSIGNEE_MISMATCH": 1, "QUANTITY_MISMATCH": 1}


def test_flag_everything_scores_badly_on_controls(report):
    """A system that flags every label gets recall 1 but low precision and fires on every control."""
    labels = set(ERROR_TYPES.values())
    rows = [dict(r, predicted=sorted(labels)) for r in report["bundles"]]
    m = metrics(rows)
    assert m["overall"]["recall"] == "1.000"
    assert Decimal(m["overall"]["precision"]) < Decimal("0.1")
    for c in NEGATIVE_CONTROLS:
        assert m["negative_controls"][c]["false_alarms"] == m["negative_controls"][c]["bundles"]


# ------------------------------------------------------------------ 200-bundle run


def test_report_header(report):
    want = COMMITTED_HASH.read_text(encoding="utf-8").split()[0]
    assert report["dataset_hash"] == want
    assert report["generator_version"] == "synth-v1"
    assert report["seed"] == 42
    assert len(report["bundles"]) == 200


def test_every_error_type_scored(report):
    per = report["metrics"]["per_error_type"]
    assert set(per) == set(ERROR_TYPES)
    for t, m in per.items():
        assert m["label"] == ERROR_TYPES[t]
        assert m["bundles"] >= 10
        assert m["tp"] + m["fn"] == m["bundles"]


def test_rule_based_reconciliation_is_perfect_on_v1(report):
    m = report["metrics"]
    for t, row in m["per_error_type"].items():
        assert (row["precision"], row["recall"]) == ("1.000", "1.000"), t
    assert m["overall"]["f1"] == "1.000"
    assert m["clean_bundles_with_false_alarm"] == 0
    assert m["unexpected_labels"] == {}
    assert sum(v["bundles"] for v in m["negative_controls"].values()) == 30
    assert all(v["false_alarms"] == 0 for v in m["negative_controls"].values())


def test_transposition_hint_on_every_weight_finding(report):
    h = report["metrics"]["weight_transposition_hint"]
    assert h["findings"] >= 10 and h["with_hint"] == h["findings"]


def test_no_floats_in_report(report):
    def walk(o):
        if isinstance(o, float):
            raise AssertionError(o)
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        if isinstance(o, list):
            for v in o:
                walk(v)

    walk(json.loads(json.dumps(report)))


def test_write_results_deterministic(report, tmp_path):
    a = write_results(report, tmp_path / "a")
    b = write_results(report, tmp_path / "b")
    for pa, pb in zip(a, b, strict=True):
        assert pa.read_bytes() == pb.read_bytes()
    md = a[1].read_text(encoding="utf-8")
    assert "| WEIGHT_TRANSPOSED | WEIGHT_VARIANCE |" in md
    assert report["dataset_hash"] in md


def test_committed_results_match_fresh_run(report, tmp_path):
    json_path, md_path = write_results(report, tmp_path)
    assert COMMITTED_RESULTS.read_bytes() == json_path.read_bytes()
    assert COMMITTED_RESULTS.with_suffix(".md").read_bytes() == md_path.read_bytes()


def test_cli_writes_results(out, tmp_path, capsys):
    assert main(["--data", str(out), "--out", str(tmp_path)]) == 0
    assert (tmp_path / f"{RESULTS_STEM}.json").exists()
    assert "overall precision 1.000 recall 1.000" in capsys.readouterr().out


def test_cli_missing_data_folder(tmp_path):
    with pytest.raises(FileNotFoundError):
        main(["--data", str(tmp_path / "nope"), "--out", str(tmp_path)])

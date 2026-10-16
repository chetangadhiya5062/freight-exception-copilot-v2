"""Synthetic generator: determinism, counts, ground truth and clean-data checks."""

import json
import re
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from freight_exceptions import containers
from freight_exceptions.dd_invoice import check_invoice
from freight_exceptions.reconcile import reconcile
from freight_exceptions.settlement import FreeTimeRule, demurrage
from freight_exceptions.synth import (
    ERROR_TYPES,
    GENERATOR_VERSION,
    NEGATIVE_CONTROLS,
    generate,
    main,
    manifest_hash,
)
from freight_exceptions.tariff_tree import ProductFacts, load_tree, search
from freight_exceptions.workflow import Case, State, investigate, load_scenario, propose

COMMITTED = Path(__file__).resolve().parent.parent / "data" / "synthetic" / "v1.sha256"
BLOCKLIST = re.compile(
    r"\b(maersk|msc|mediterranean shipping|cma cgm|hapag|cosco|evergreen|ocean network express"
    r"|yang ming|hmm|zim|acme|dhl|kuehne|expeditors|flexport|schenker|walmart|amazon)\b",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("synth") / "v1"
    generate(d, seed=42, count=200)
    return d


@pytest.fixture(scope="module")
def bundles(out) -> list[Path]:
    return sorted(out.glob("bundle_*"))


def _truth(b: Path) -> dict:
    return json.loads((b / "ground_truth.json").read_text(encoding="utf-8"))


def _files(d: Path) -> dict[str, bytes]:
    return {
        p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()
    }


def _has_float(obj) -> bool:
    if isinstance(obj, float):
        return True
    if isinstance(obj, dict):
        return any(_has_float(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_float(v) for v in obj)
    return False


# ------------------------------------------------------------------ determinism


def test_same_seed_same_files_and_hash(out, tmp_path):
    again = tmp_path / "v1"
    h = generate(again, seed=42, count=200)
    assert h == manifest_hash(out)
    assert _files(again) == _files(out)


def test_other_seed_other_hash(out, tmp_path):
    assert generate(tmp_path / "s43", seed=43, count=200) != manifest_hash(out)


def test_hash_matches_committed(out):
    assert manifest_hash(out) == COMMITTED.read_text(encoding="utf-8").split()[0]


def test_regenerate_into_same_folder_replaces_bundles(tmp_path):
    d = tmp_path / "v1"
    generate(d, seed=1, count=5)
    h = generate(d, seed=1, count=3)
    assert len(list(d.glob("bundle_*"))) == 3
    assert h == generate(tmp_path / "fresh", seed=1, count=3)


def test_refuses_folder_with_foreign_files(tmp_path):
    (tmp_path / "notes.txt").write_text("keep me", encoding="utf-8")
    with pytest.raises(ValueError, match="not a generator folder"):
        generate(tmp_path, seed=1, count=1)
    assert (tmp_path / "notes.txt").exists()


def test_manifest_lists_every_file(out):
    lines = (out / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines()
    paths = [line.split("  ", 1)[1] for line in lines]
    assert paths == sorted(paths)
    assert set(paths) == set(_files(out)) - {"MANIFEST.sha256"}


def test_cli_expect_ok_and_mismatch(tmp_path, capsys):
    good = tmp_path / "good.sha256"
    good.write_text(COMMITTED.read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["--out", str(tmp_path / "a"), "--expect", str(good)]) == 0
    assert manifest_hash(tmp_path / "a") in capsys.readouterr().out
    bad = tmp_path / "bad.sha256"
    bad.write_text("0" * 64 + "\n", encoding="utf-8")
    assert main(["--out", str(tmp_path / "b"), "--count", "3", "--expect", str(bad)]) == 1


# ------------------------------------------------------------------ counts


def test_200_bundles_60_40(bundles):
    assert len(bundles) == 200
    kinds = Counter("error" if _truth(b)["injected"] else "clean" for b in bundles)
    assert kinds == {"clean": 120, "error": 80}


def test_every_error_type_at_least_10(bundles):
    types = Counter(i["type"] for b in bundles for i in _truth(b)["injected"])
    assert set(types) == set(ERROR_TYPES)
    assert min(types.values()) >= 10


def test_negative_controls_only_on_clean_bundles(bundles):
    controls = Counter()
    for b in bundles:
        t = _truth(b)
        for c in t["negative_controls"]:
            assert not t["injected"]
            assert c["expected_finding"] is None
            controls[c["type"]] += 1
    assert set(controls) == set(NEGATIVE_CONTROLS)
    assert min(controls.values()) >= 10


def test_ground_truth_header(bundles):
    for i, b in enumerate(bundles, start=1):
        t = _truth(b)
        assert t["bundle_id"] == f"bundle_{i:04d}" == b.name
        assert t["seed"] == 42
        assert t["generator_version"] == GENERATOR_VERSION


# ------------------------------------------------------------------ data rules


def test_no_floats_except_confidence(bundles):
    for b in bundles:
        for p in b.rglob("*.json"):
            obj = json.loads(p.read_text(encoding="utf-8"))
            if p.parent.name == "documents":
                for f in obj["fields"].values():
                    assert not _has_float(f["value"]), p
                    assert 0.9 <= f["confidence"] <= 0.99
            else:
                assert not _has_float(obj), p


def test_container_numbers_valid_and_invented(bundles):
    for b in bundles:
        ship = json.loads((b / "shipment.json").read_text(encoding="utf-8"))
        c = ship["container_no"]
        assert containers.is_valid(c)
        assert c.startswith("ZX")
        for p in (b / "documents").glob("*.json"):
            v = json.loads(p.read_text(encoding="utf-8"))["fields"]["container_no"]["value"]
            assert containers.normalise(v) == c


def test_party_names_invented(bundles):
    for b in bundles:
        texts = [
            json.loads((b / "shipment.json").read_text(encoding="utf-8")),
            json.loads((b / "contract.json").read_text(encoding="utf-8")),
        ]
        texts += [
            json.loads(p.read_text(encoding="utf-8")) for p in (b / "documents").glob("*.json")
        ]
        for name in _party_names(texts):
            assert name.upper().startswith("EXAMPLE"), (b.name, name)
            assert not BLOCKLIST.search(name), (b.name, name)


def _party_names(objs) -> list[str]:
    names = []
    for o in objs:
        for k in ("consignee", "shipper", "carrier", "terminal"):
            if k in o:
                names.append(o[k])
        for k, f in o.get("fields", {}).items():
            if k in ("consignee", "shipper", "carrier"):
                names.append(f["value"])
    return names


def test_blocklist_catches_real_names():
    assert BLOCKLIST.search("Maersk Line")
    assert BLOCKLIST.search("ACME DATA CENTERS")
    assert not BLOCKLIST.search("Example Importer 7 LLC")


def test_every_bundle_loads(bundles):
    for b in bundles:
        sc = load_scenario(b)
        types = {d.doc_type for d in sc["documents"]}
        missing = "HOUSE_BL_MISSING" in {i["type"] for i in _truth(b)["injected"]}
        assert ("house_bl" in types) is not missing
        assert "arrival_notice" in types
        assert "commercial_invoice" in types


def test_expected_state(bundles):
    for b in bundles:
        t = _truth(b)
        missing = any(i["type"] == "HOUSE_BL_MISSING" for i in t["injected"])
        assert t["expected_state"] == (
            State.WAITING_DOCS.value if missing else State.AWAITING_APPROVAL.value
        )


def test_workflow_reaches_expected_state(bundles, rates, data_dir):
    """Rates come from data/rates.json only; no bundle escalates for a missing rate."""
    for b in bundles:
        sc = load_scenario(b)
        case = Case(b.name, sc["shipment"]["container_no"], "CUSTOMS_HOLD")
        investigate(
            case,
            sc,
            rates,
            data_dir / "tariff_tree_subset.json",
            date.fromisoformat(sc["shipment"]["as_of"]),
        )
        if case.state == State.INVESTIGATING:
            propose(case, sc)
        assert case.state.value == _truth(b)["expected_state"], (b.name, case.context)


def test_tree_search_finds_true_code(bundles, data_dir):
    tree = load_tree(data_dir / "tariff_tree_subset.json")
    for b in bundles:
        sc = load_scenario(b)
        p = sc["product"]
        best = search(tree, ProductFacts(p["description"], p["attributes"])).candidates[0]
        assert best.code == _truth(b)["fields"]["commercial_invoice"]["hts_code"], b.name


# ------------------------------------------------------------------ clean data is clean


def _rule(sc) -> FreeTimeRule:
    return FreeTimeRule.from_json(sc["contract"]["free_time"])


def test_clean_bundles_have_no_findings_or_defects(bundles):
    for b in bundles:
        if _truth(b)["injected"]:
            continue
        sc = load_scenario(b)
        bad = [f.rule_id for f in reconcile(sc["documents"]) if f.severity != "info"]
        assert bad == [], b.name
        discharge = date.fromisoformat(sc["shipment"]["discharged_on"])
        assert check_invoice(sc["dd_invoice"], _rule(sc), discharge).defects == [], b.name


def test_generator_total_matches_settlement(bundles):
    """Two implementations of the tier sum agree (the generator does not call settlement)."""
    for b in bundles:
        sc = load_scenario(b)
        inv = sc["dd_invoice"]
        discharge = date.fromisoformat(sc["shipment"]["discharged_on"])
        ours = demurrage(_rule(sc), discharge, date.fromisoformat(inv["charge_end"]))
        assert Decimal(inv["total_amount_usd"]) == ours.total, b.name
        assert ours.chargeable_days >= 1


def test_money_strings_have_two_decimals(bundles):
    for b in bundles:
        sc = load_scenario(b)
        assert re.fullmatch(r"\d+\.\d{2}", sc["dd_invoice"]["total_amount_usd"])
        assert re.fullmatch(r"\d+\.\d{2}", sc["shipment"]["entered_value_usd"])


# ------------------------------------------------------------------ injected errors


def _injected(bundles, kind: str):
    for b in bundles:
        for i in _truth(b)["injected"]:
            if i["type"] == kind:
                yield b, i


def _doc(b: Path, doc_type: str) -> dict:
    for p in (b / "documents").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        if d["doc_type"] == doc_type:
            return d
    raise KeyError(doc_type)


@pytest.mark.parametrize("kind", ["WEIGHT_TRANSPOSED", "HTS_SWAPPED", "QUANTITY_CHANGED"])
def test_document_errors_change_the_stated_field(bundles, kind):
    for b, i in _injected(bundles, kind):
        assert i["expected_finding"] == ERROR_TYPES[kind]
        assert i["injected"] != i["correct"]
        assert str(_doc(b, i["doc"])["fields"][i["field"]]["value"]) == i["injected"]
        assert _truth(b)["fields"][i["doc"]][i["field"]] == i["correct"]


def test_transposed_weight_uses_same_digits_beyond_tolerance(bundles):
    for _, i in _injected(bundles, "WEIGHT_TRANSPOSED"):
        a, w = Decimal(i["correct"]), Decimal(i["injected"])
        assert sorted(i["correct"]) == sorted(i["injected"])
        assert abs(a - w) > 50 and abs(a - w) / a * 100 > 2


@pytest.mark.parametrize(
    "kind,needle",
    [
        ("FREE_TIME_WRONG", "free days; contract gives"),
        ("FMC_STATEMENT_MISSING", "consistent with FMC rules"),
        ("INVOICE_LATE", "days after last charge (limit 30)"),
    ],
)
def test_dd_errors_give_exactly_one_defect(bundles, kind, needle):
    seen = 0
    for b, _ in _injected(bundles, kind):
        sc = load_scenario(b)
        discharge = date.fromisoformat(sc["shipment"]["discharged_on"])
        defects = check_invoice(sc["dd_invoice"], _rule(sc), discharge).defects
        assert len(defects) == 1 and needle in defects[0], (b.name, defects)
        assert _truth(b)["expected_dd_defects"] == [ERROR_TYPES[kind]]
        seen += 1
    assert seen >= 10


def test_negative_controls_change_format_only(bundles):
    for b in bundles:
        for c in _truth(b)["negative_controls"]:
            v = _doc(b, c["doc"])["fields"][c["field"]]["value"]
            assert v == c["shown"] != c["correct"]
            if c["type"] == "CONTAINER_SPACED":
                assert containers.normalise(v) == c["correct"]
            else:
                # case and punctuation only; test_clean_bundles_* checks there is no finding
                assert v == v.upper() and "," in v

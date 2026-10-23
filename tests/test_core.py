"""Unit tests for the deterministic core. Run:  uv run pytest -v"""

import json
import shutil
from datetime import date
from decimal import Decimal

import pytest

from freight_exceptions import containers
from freight_exceptions.audit import AuditLog
from freight_exceptions.dd_invoice import check_invoice
from freight_exceptions.modelio import FakeBackend
from freight_exceptions.models import Document, valid_ref
from freight_exceptions.rates import RateEntry, RateNotFound, RateTable
from freight_exceptions.reconcile import looks_transposed, reconcile
from freight_exceptions.settlement import (
    FreeTimeRule,
    FreeTimeStart,
    Tier,
    demurrage,
    duty,
    hmf,
    last_free_day,
    mpf,
)
from freight_exceptions.tariff_tree import (
    LLMNavigator,
    ProductFacts,
    load_legal_notes,
    load_tree,
    search,
)
from freight_exceptions.workflow import load_scenario


def rule(**kw):
    base = dict(
        free_days=4,
        tiers=[Tier(1, 4, Decimal("175")), Tier(5, None, Decimal("300"))],
        starts=FreeTimeStart.DAY_AFTER_DISCHARGE,
    )
    base.update(kw)
    return FreeTimeRule(**base)


class TestContainers:
    def test_valid_check_digit(self):
        assert containers.is_valid("ZXOU8849202")
        assert containers.is_valid("ZXOU 884920-2")

    def test_invalid_check_digit(self):
        assert not containers.is_valid("ZXOU8849203")
        assert not containers.is_valid("ZXO8849202")


class TestRatesAndFees:
    @pytest.mark.parametrize("code", ["8471.50.0150", "8471.30.0100"])
    def test_server_and_laptop_codes_are_free(self, rates, code):
        r = duty(rates, code, Decimal("150000"), date(2026, 9, 30), "VN")
        assert r.total_duty == Decimal("0.00")

    def test_mpf_rate_and_fiscal_year_caps(self, rates):
        assert mpf(rates, Decimal("150000"), date(2026, 9, 30)) == Decimal("519.60")
        # FY2026 vs FY2027 maximum - same goods, one day apart
        assert mpf(rates, Decimal("1000000"), date(2026, 9, 30)) == Decimal("651.50")
        assert mpf(rates, Decimal("1000000"), date(2026, 10, 1)) == Decimal("670.86")
        assert mpf(rates, Decimal("100"), date(2026, 10, 1)) == Decimal("34.58")

    def test_hmf(self, rates):
        assert hmf(rates, Decimal("150000"), date(2026, 9, 30)) == Decimal("187.50")

    def test_missing_rate_stops_instead_of_guessing(self, rates):
        with pytest.raises(RateNotFound):
            duty(rates, "8517.62.0090", Decimal("1000"), date(2026, 9, 30), "VN")

    def test_additional_duty_respects_window_and_origin(self, rates):
        # Illustrative programme, NOT a real tariff: 10% on 8471 from origin XX in a 3-day window.
        t = RateTable(
            rates.entries
            + [
                RateEntry(
                    "addl:TEST:8471",
                    Decimal("0.10"),
                    date(2026, 3, 1),
                    date(2026, 3, 3),
                    applies_to_origins=("XX",),
                )
            ]
        )
        inside = duty(t, "8471.50.0150", Decimal("1000"), date(2026, 3, 2), "XX")
        outside = duty(t, "8471.50.0150", Decimal("1000"), date(2026, 3, 4), "XX")
        other = duty(t, "8471.50.0150", Decimal("1000"), date(2026, 3, 2), "VN")
        assert inside.total_duty == Decimal("100.00")
        assert outside.total_duty == Decimal("0.00")
        assert other.total_duty == Decimal("0.00")


def _addl(key, rate, origins=None, start=date(2026, 1, 1), end=None):
    return RateEntry(key, Decimal(rate), start, end, applies_to_origins=origins)


class TestAdditionalDuties:
    on = date(2026, 3, 2)

    def test_float_amount_is_read_as_exact_decimal(self, tmp_path):
        p = tmp_path / "rates.json"
        p.write_text(
            '{"rates": [{"key": "fee:X", "rate": 0.123456789012345678901,'
            ' "minimum": 33.58, "valid_from": "2026-01-01"}]}',
            encoding="utf-8",
        )
        e = RateTable.load(p).lookup("fee:X", self.on)
        assert e.rate == Decimal("0.123456789012345678901") and e.minimum == Decimal("33.58")

    def test_scenario_float_amount_is_read_as_exact_decimal(self, scenario_dir, tmp_path):
        folder = tmp_path / "s"
        shutil.copytree(scenario_dir, folder)
        ship = folder / "shipment.json"
        ship.write_text(
            ship.read_text(encoding="utf-8").replace(
                '"entered_value_usd": "150000.00"', '"entered_value_usd": 150000.10'
            ),
            encoding="utf-8",
        )
        v = load_scenario(folder)["shipment"]["entered_value_usd"]
        assert v == Decimal("150000.10") and isinstance(v, Decimal)

    @pytest.mark.parametrize(
        "key", ["addl:8471", "addl::8471", "addl:X:84a1", "addl:X:", "addl:X Y:84"]
    )
    def test_bad_key_raises(self, key):
        with pytest.raises(RateNotFound, match="Bad additional-duty key"):
            RateTable([_addl(key, "0.1")]).additional_duties("8471500150", self.on, "VN")

    def test_origin_row_beats_all_origins_row(self):
        t = RateTable([_addl("addl:P:8471", "0.01"), _addl("addl:P:8471", "0.25", ("CN",))])
        assert [e.rate for e in t.additional_duties("8471500150", self.on, "CN")] == [
            Decimal("0.25")
        ]
        assert [e.rate for e in t.additional_duties("8471500150", self.on, "VN")] == [
            Decimal("0.01")
        ]
        r = duty(
            RateTable([_addl("duty:8471.50.0150", "0")] + t.entries),
            "8471.50.0150",
            Decimal("1000"),
            self.on,
            "CN",
        )
        assert r.total_duty == Decimal("250.00")

    def test_two_origin_rows_of_one_programme_overlapping_raise(self):
        t = RateTable(
            [_addl("addl:P:8471", "0.1", ("CN",)), _addl("addl:P:84", "0.2", ("CN", "VN"))]
        )
        with pytest.raises(RateNotFound, match="Ambiguous"):
            t.additional_duties("8471500150", self.on, "CN")

    def test_two_all_origin_rows_of_one_programme_overlapping_raise(self):
        t = RateTable(
            [_addl("addl:P:8471", "0.1"), _addl("addl:P:8471", "0.2", None, date(2026, 3, 2))]
        )
        with pytest.raises(RateNotFound, match="Ambiguous"):
            t.additional_duties("8471500150", self.on, "VN")

    def test_adjacent_windows_do_not_overlap(self):
        t = RateTable(
            [
                _addl("addl:P:8471", "0.1", None, date(2026, 1, 1), date(2026, 3, 1)),
                _addl("addl:P:8471", "0.2", None, date(2026, 3, 2)),
            ]
        )
        assert [e.rate for e in t.additional_duties("8471500150", self.on, "VN")] == [
            Decimal("0.2")
        ]

    def test_different_programmes_stack(self):
        t = RateTable([_addl("addl:A:8471", "0.1"), _addl("addl:B:84", "0.05", ("VN",))])
        assert sum(e.rate for e in t.additional_duties("8471500150", self.on, "VN")) == Decimal(
            "0.15"
        )


class TestDemurrage:
    def test_scenario_numbers(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 7))
        assert r.last_free_day == date(2026, 10, 2)
        assert r.chargeable_days == 5
        assert r.total == Decimal("1000.00")  # 4 x 175 + 1 x 300
        assert r.next_day_rate == Decimal("300")

    def test_no_charge_within_free_time(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 2))
        assert r.total == Decimal("0.00")

    def test_pickup_stops_the_clock(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 30), picked_up=date(2026, 10, 4))
        assert r.chargeable_days == 2
        assert r.total == Decimal("350.00")

    def test_weekends_excluded_when_contract_says_so(self):
        # Discharged Fri 2 Oct 2026; free days Mon 5 - Thu 8; first charge Fri 9
        r = rule(exclude_weekends=True)
        assert last_free_day(r, date(2026, 10, 2)) == date(2026, 10, 8)

    def test_discharge_day_counts_variant(self):
        assert last_free_day(rule(starts="discharge_day"), date(2026, 9, 28)) == date(2026, 10, 1)


class TestReconcile:
    @pytest.fixture
    def docs(self, scenario_dir):
        return [
            Document.from_json(json.loads(p.read_text()))
            for p in sorted((scenario_dir / "documents").glob("*.json"))
        ]

    def test_finds_weight_and_hts_issues_only(self, docs):
        ids = {f.rule_id for f in reconcile(docs)}
        assert "WEIGHT_VARIANCE" in ids
        assert "HTS_MISMATCH" in ids
        assert "CONSIGNEE_MISMATCH" not in ids  # punctuation/case differences are normalised
        assert "CONTAINER_MISMATCH" not in ids  # spaced format normalised

    def test_every_finding_has_evidence(self, docs):
        for f in reconcile(docs):
            assert f.evidence, f.rule_id

    def test_transposition_hint(self):
        assert looks_transposed(Decimal("1840"), Decimal("1480"))
        assert not looks_transposed(Decimal("1840"), Decimal("1850"))


class TestTariffTreeSearch:
    @pytest.fixture
    def tree(self, data_dir):
        return load_tree(data_dir / "tariff_tree_subset.json")

    @pytest.fixture
    def notes(self, data_dir):
        return load_legal_notes(data_dir / "tariff_tree_subset.json")

    @pytest.fixture
    def facts(self, scenario_dir):
        p = json.loads((scenario_dir / "product_facts.json").read_text())
        return ProductFacts(p["description"], p["attributes"])

    def test_server_classified_as_processing_unit(self, tree, facts):
        res = search(tree, facts)
        assert res.candidates[0].code == "8471.50.0150"
        path = [c for c, _ in res.candidates[0].path]
        assert path == ["84", "8471", "8471.50.01", "8471.50.0150"]

    def test_laptop_code_rejected_with_reasons(self, tree, facts):
        res = search(tree, facts)
        why = dict(res.rejected)["8471.30.0100"]
        assert "unit_weight_kg=46 exceeds max 10" in why

    def test_laptop_goes_to_8471_30(self, tree):
        f = ProductFacts(
            "Portable laptop notebook computer with keyboard and display",
            {"portable": True, "unit_weight_kg": 1.6, "has_keyboard": True, "has_display": True},
        )
        assert search(tree, f).candidates[0].code == "8471.30.0100"

    def test_llm_navigator_plugs_in_through_the_model_interface(self, tree, facts, notes):
        def answer(code: str, reason: str) -> str:
            return json.dumps({"choices": [{"code": code, "score": 0.9, "reason": reason}]})

        def fake_llm(request) -> str:
            prompt = request.prompt_text
            if "Current node: HTS" in prompt:
                return answer("84", "machines")
            if "Current node: 84 " in prompt:
                return answer("8471", "ADP machines")
            if "Current node: 8471 " in prompt:
                return answer("8471.50.01", "processing units")
            return answer("8471.50.0150", "other")

        res = search(
            tree, facts, navigator=LLMNavigator(FakeBackend(nav_fn=fake_llm), legal_notes=notes)
        )
        assert res.candidates[0].code == "8471.50.0150"
        assert all(s.error is None and s.call is not None for s in res.steps)

    def test_constraints_override_the_llm(self, tree, facts, notes):
        def stubborn_llm(request) -> str:  # keeps insisting on the laptop code
            prompt = request.prompt_text
            if "Current node: HTS" in prompt:
                return json.dumps({"choices": [{"code": "84", "score": 0.9, "reason": ""}]})
            if "Current node: 84 " in prompt:
                return json.dumps({"choices": [{"code": "8471", "score": 0.9, "reason": ""}]})
            return json.dumps({"choices": [{"code": "8471.30.0100", "score": 0.9, "reason": ""}]})

        res = search(
            tree, facts, navigator=LLMNavigator(FakeBackend(nav_fn=stubborn_llm), legal_notes=notes)
        )
        assert "8471.30.0100" not in [c.code for c in res.candidates]


class TestDDInvoice:
    @pytest.fixture
    def inv(self, scenario_dir):
        return json.loads((scenario_dir / "dd_invoice.json").read_text())

    def test_scenario_invoice_defects(self, inv):
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert not res.enforceable
        assert res.recomputed_total == Decimal("1000.00")
        assert any("FMC" in d for d in res.defects)
        assert res.dispute_by == date(2026, 11, 6)

    def test_late_invoice_unenforceable(self, inv):
        inv.update(
            fmc_compliance_statement="Consistent with 46 CFR 541",
            free_time_days=4,
            charge_start="2026-10-03",
            total_amount_usd="1000.00",
            invoice_date="2026-11-20",
        )
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert len(res.defects) == 1
        assert "limit 30" in res.defects[0]
        assert not res.enforceable

    def test_clean_invoice(self, inv):
        inv.update(
            fmc_compliance_statement="Consistent with 46 CFR 541",
            free_time_days=4,
            charge_start="2026-10-03",
            total_amount_usd="1000.00",
        )
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert res.defects == []
        assert res.enforceable


class TestMalformedInvoice:
    """B14: a malformed invoice field is a defect on the invoice, never an exception."""

    @pytest.fixture
    def inv(self, scenario_dir):
        inv = json.loads((scenario_dir / "dd_invoice.json").read_text())
        inv.update(fmc_compliance_statement="Consistent with 46 CFR 541", free_time_days=4)
        return inv

    @pytest.mark.parametrize(
        "key, bad, label",
        [
            ("free_time_days", "four", "Free time allowed"),
            ("free_time_days", "4.5", "Free time allowed"),
            ("free_time_days", "", "Free time allowed"),
            ("total_amount_usd", "abc", "Total amount due"),
            ("total_amount_usd", "1,3", "Total amount due"),
            ("total_amount_usd", "", "Total amount due"),
            ("invoice_date", "07/10/2026", "Invoice date"),
            ("charge_start", "x", "First date of charges"),
            ("charge_end", "tomorrow", "Last date of charges"),
        ],
    )
    def test_unreadable_field_becomes_a_missing_content_defect(self, inv, key, bad, label):
        inv[key] = bad
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert f"Missing required content: {label}" in " | ".join(res.defects)
        assert any(d.startswith("Missing required content") and label in d for d in res.defects)
        assert not res.enforceable

    def test_unreadable_values_are_quoted_in_the_defect(self, inv):
        inv["total_amount_usd"] = "abc"
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert "Missing required content: Total amount due (unreadable: 'abc')" in res.defects

    def test_checks_that_need_the_unreadable_field_are_skipped(self, inv):
        inv["charge_end"] = "tomorrow"
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert res.recomputed_total is None and res.billed_total is None
        assert res.dispute_by is None
        inv["total_amount_usd"] = "abc"
        inv["charge_end"] = "2026-10-07"
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert res.billed_total is None
        assert not any(d.startswith("Billed USD") for d in res.defects)

    def test_comma_grouped_total_is_read(self, inv):
        inv["total_amount_usd"] = "1,000.00"
        inv["charge_start"] = "2026-10-03"
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert res.billed_total == Decimal("1000.00")
        assert res.defects == []

    def test_invoice_dated_before_the_last_charge_is_a_defect(self, inv):
        inv.update(invoice_date="2026-10-01", charge_start="2026-10-03", total_amount_usd="1000.00")
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        assert res.defects == ["Invoice dated 6 days before the last charge (2026-10-07)"]
        assert res.dispute_by == date(2026, 10, 31)

    def test_that_defect_has_a_score_label(self):
        from freight_exceptions.score import dd_labels

        assert dd_labels(["Invoice dated 6 days before the last charge (2026-10-07)"]) == {
            "INVOICE_DATE_BEFORE_CHARGE"
        }


def doc_of(doc_type, **fields):
    from freight_exceptions.models import Document, Evidence, ExtractedField

    d = Document(f"{doc_type}-1", doc_type)
    for i, (name, value) in enumerate(fields.items()):
        ev = Evidence(d.doc_id, 1, (i, i, i + 10, i + 10), 0.99)
        d.fields[name] = ExtractedField(name, value, ev)
    return d


def finding(findings, rule_id):
    hits = [f for f in findings if f.rule_id == rule_id]
    assert len(hits) <= 1, hits
    return hits[0] if hits else None


class TestReconcileAmounts:
    """B15: extractor-style amounts ("1,840", "$150,000.00") and a zero reference weight."""

    def test_comma_weights_compare_as_numbers(self):
        docs = [
            doc_of("packing_list", gross_weight_kg="18,400"),
            doc_of("house_bl", gross_weight_kg="18400"),
        ]
        assert reconcile(docs) == []

    def test_comma_weight_variance_is_found_with_the_transposition_hint(self):
        docs = [
            doc_of("packing_list", gross_weight_kg="1,840"),
            doc_of("house_bl", gross_weight_kg="1480"),
        ]
        f = finding(reconcile(docs), "WEIGHT_VARIANCE")
        assert f.values == {"packing_list": "1840", "house_bl": "1480"}
        assert f.hypothesis and "transposition" in f.hypothesis

    def test_dollar_values_compare_as_money(self):
        same = [
            doc_of("commercial_invoice", total_value_usd="$150,000.00"),
            doc_of("entry_summary_draft", total_value_usd="150000.00"),
        ]
        assert finding(reconcile(same), "VALUE_MISMATCH") is None
        other = [
            doc_of("commercial_invoice", total_value_usd="$150,000.00"),
            doc_of("entry_summary_draft", total_value_usd="$151,000.00"),
        ]
        assert finding(reconcile(other), "VALUE_MISMATCH") is not None

    def test_comma_quantity_compares_as_a_whole_number(self):
        same = [doc_of("commercial_invoice", quantity="1,200"), doc_of("house_bl", quantity="1200")]
        assert finding(reconcile(same), "QUANTITY_MISMATCH") is None
        other = [
            doc_of("commercial_invoice", quantity="1,200"),
            doc_of("house_bl", quantity="1,201"),
        ]
        assert finding(reconcile(other), "QUANTITY_MISMATCH") is not None

    @pytest.mark.parametrize(
        "field, doc_types, bad",
        [
            ("gross_weight_kg", ("packing_list", "house_bl"), "about 18 t"),
            ("gross_weight_kg", ("packing_list", "house_bl"), None),
            ("total_value_usd", ("commercial_invoice", "house_bl"), "12.000,50"),
            ("quantity", ("commercial_invoice", "house_bl"), "12.5"),
        ],
    )
    def test_unreadable_number_is_a_finding_with_evidence_not_a_crash(self, field, doc_types, bad):
        good = {"gross_weight_kg": "18400", "total_value_usd": "100.00", "quantity": "12"}[field]
        a, b = doc_of(doc_types[0], **{field: good}), doc_of(doc_types[1], **{field: bad})
        findings = reconcile([a, b])
        f = finding(findings, "UNREADABLE_NUMBER")
        assert f is not None and f.severity == "warning"
        assert f.evidence == [b.fields[field].evidence.ref()]
        assert {x.rule_id for x in findings} == {"UNREADABLE_NUMBER"}  # no guessed comparison

    def test_zero_reference_weight_is_a_variance(self):
        docs = [
            doc_of("packing_list", gross_weight_kg="0"),
            doc_of("house_bl", gross_weight_kg="18400"),
        ]
        f = finding(reconcile(docs), "WEIGHT_VARIANCE")
        assert f is not None
        assert "reference weight is 0" in f.message and "n/a" in f.message
        assert f.values == {"packing_list": "0", "house_bl": "18400"}
        assert len(f.evidence) == 2

    def test_zero_reference_weight_uses_the_same_kg_tolerance_as_any_other_reference(self):
        from freight_exceptions.reconcile import WEIGHT_TOLERANCE_KG

        def run(other):
            docs = [
                doc_of("packing_list", gross_weight_kg="0"),
                doc_of("house_bl", gross_weight_kg=str(other)),
            ]
            return finding(reconcile(docs), "WEIGHT_VARIANCE")

        assert run(0) is None
        assert run(WEIGHT_TOLERANCE_KG) is None
        assert run(WEIGHT_TOLERANCE_KG + 1) is not None


class TestAudit:
    def test_tamper_is_detected(self):
        log = AuditLog(clock=lambda: "2026-10-07T00:00:00Z")
        log.append("C1", "a", "x", {"amount": Decimal("10.00")})
        log.append("C1", "b", "y", {"ok": True})
        assert log.verify() == (True, None)
        log.entries[0]["data"]["amount"] = "1.00"
        assert log.verify() == (False, 1)


class TestStrictEvidence:
    """B9: evidence is never made up. A missing page or confidence is an error; a missing or
    untrusted box means no box reference and a review finding."""

    @staticmethod
    def page(doc_id="PL-X", trusted=True, **overrides):
        field = {"page": 1, "value": "1840", "confidence": 0.95, "bbox": [10, 20, 90, 40]}
        field.update(overrides)
        return {
            "doc_id": doc_id,
            "doc_type": "packing_list",
            "extractor": "ollama:m@p/v1",
            "bbox_trusted": trusted,
            "fields": {"gross_weight_kg": field},
        }

    def test_a_complete_field_keeps_its_box_reference(self):
        doc = Document.from_json(self.page())
        ev = doc.get("gross_weight_kg").evidence
        assert ev.ref() == "PL-X#p1[10, 20, 90, 40]"
        assert doc.get("gross_weight_kg").cite() == "PL-X#p1[10, 20, 90, 40]"

    @pytest.mark.parametrize("missing", ["page", "confidence", "value"])
    def test_a_missing_required_key_is_an_error_naming_the_field(self, missing):
        obj = self.page()
        del obj["fields"]["gross_weight_kg"][missing]
        with pytest.raises(ValueError, match=r"PL-X.*gross_weight_kg.*" + missing):
            Document.from_json(obj)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"page": 0},
            {"page": "1"},
            {"page": True},
            {"confidence": 1.5},
            {"confidence": -0.1},
            {"confidence": "high"},
            {"confidence": float("nan")},
            {"bbox": [10, 20, 90]},
            {"bbox": [0, 0, 0, 0]},
            {"bbox": [90, 20, 10, 40]},
            {"bbox": [10, 40, 90, 20]},
            {"bbox": [-1, 20, 90, 40]},
            {"bbox": ["a", 20, 90, 40]},
            {"bbox": [10.5, 20, 90, 40]},
        ],
    )
    def test_a_malformed_page_box_or_confidence_is_an_error(self, overrides):
        with pytest.raises(ValueError, match="PL-X.*gross_weight_kg"):
            Document.from_json(self.page(**overrides))

    def test_a_field_without_a_box_has_no_box_reference(self):
        obj = self.page()
        del obj["fields"]["gross_weight_kg"]["bbox"]
        ev = Document.from_json(obj).get("gross_weight_kg").evidence
        assert ev.bbox is None and ev.ref() is None

    def test_an_untrusted_page_never_gets_a_box(self):
        obj = self.page(trusted=False)  # extract writes bbox_raw only, but even a stray bbox
        obj["fields"]["gross_weight_kg"]["bbox_raw"] = [1, 2, 3, 4]
        obj["fields"]["gross_weight_kg"]["bbox"] = [1, 2, 3, 4]
        assert Document.from_json(obj).get("gross_weight_kg").evidence.bbox is None

    def test_cite_falls_back_to_a_tool_result_reference(self):
        obj = self.page(trusted=False)
        del obj["fields"]["gross_weight_kg"]["bbox"]
        f = Document.from_json(obj).get("gross_weight_kg")
        assert f.cite() == "tool:extract:PL-X#p1/gross_weight_kg"
        assert valid_ref(f.cite())

    @pytest.mark.parametrize(
        "ref, ok",
        [
            ("PL-X#p1[10, 20, 90, 40]", True),
            ("bundle_0001:packing_list#p2[0, 0, 5, 5]", True),
            ("tool:extract:PL-X#p1/gross_weight_kg", True),
            ("PL-X#p1[0, 0, 0, 0]", False),
            ("PL-X#p0[1, 2, 3, 4]", False),
            ("PL-X#p1[1, 2, 3]", False),
            ("PL-X#p1[1,2,3,4]", False),
            ("PL-X#p1[9, 2, 3, 4]", False),
            ("PL-X#p1[1, 9, 3, 4]", False),
            ("PL-X[1, 2, 3, 4]", False),
            ("garbage", False),
            ("", False),
            ("tool:extract:PL-X#p1/", False),
            ("tool:other:PL-X#p1/f", False),
        ],
    )
    def test_valid_ref(self, ref, ok):
        assert valid_ref(ref) is ok

    def test_findings_on_a_box_less_page_cite_tool_results_and_ask_for_review(self):
        pl = self.page(trusted=False, value="1840")
        del pl["fields"]["gross_weight_kg"]["bbox"]
        bl = self.page(doc_id="HBL-X", value="1480")
        bl["doc_type"] = "house_bl"
        findings = reconcile([Document.from_json(pl), Document.from_json(bl)])
        refs = [r for f in findings for r in f.evidence]
        assert not [r for r in refs if "[0, 0, 0, 0]" in r]
        assert all(valid_ref(r) for r in refs)
        variance = next(f for f in findings if f.rule_id == "WEIGHT_VARIANCE")
        assert variance.evidence == [
            "tool:extract:PL-X#p1/gross_weight_kg",
            "HBL-X#p1[10, 20, 90, 40]",
        ]
        review = [f for f in findings if f.rule_id == "NO_EVIDENCE_BOX"]
        assert len(review) == 1 and review[0].severity == "info"
        assert review[0].evidence == ["tool:extract:PL-X#p1/gross_weight_kg"]
        assert "needs human check" in review[0].message

    def test_a_low_confidence_is_not_skipped_when_the_confidence_is_given(self):
        obj = self.page(confidence=0.5)
        findings = reconcile([Document.from_json(obj)])
        assert [f.rule_id for f in findings] == ["LOW_CONFIDENCE"]

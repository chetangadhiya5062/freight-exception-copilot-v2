"""Unit tests for the deterministic core. Run:  python -m unittest discover -s tests -v"""

import json
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from freight_exceptions import containers  # noqa: E402
from freight_exceptions.audit import AuditLog  # noqa: E402
from freight_exceptions.dd_invoice import check_invoice  # noqa: E402
from freight_exceptions.models import Document  # noqa: E402
from freight_exceptions.rates import RateEntry, RateNotFound, RateTable  # noqa: E402
from freight_exceptions.reconcile import looks_transposed, reconcile  # noqa: E402
from freight_exceptions.settlement import (  # noqa: E402
    FreeTimeRule,
    Tier,
    demurrage,
    duty,
    hmf,
    last_free_day,
    mpf,
)
from freight_exceptions.tariff_tree import LLMNavigator, ProductFacts, load_tree, search  # noqa: E402

DATA = ROOT / "data"
SCEN = DATA / "scenario_mscu8849201"
RATES = RateTable.load(DATA / "rates.json")


def rule(**kw):
    base = dict(free_days=4, tiers=[Tier(1, 4, Decimal("175")), Tier(5, None, Decimal("300"))])
    base.update(kw)
    return FreeTimeRule(**base)


class TestContainers(unittest.TestCase):
    def test_valid_check_digit(self):
        self.assertTrue(containers.is_valid("MSCU8849201"))
        self.assertTrue(containers.is_valid("MSCU 884920-1"))

    def test_invalid_check_digit(self):
        self.assertFalse(containers.is_valid("MSCU8849202"))
        self.assertFalse(containers.is_valid("MSC8849201"))


class TestRatesAndFees(unittest.TestCase):
    def test_server_and_laptop_codes_are_free(self):
        for code in ("8471.50.0150", "8471.30.0100"):
            r = duty(RATES, code, Decimal("150000"), date(2026, 9, 30), "VN")
            self.assertEqual(r.total_duty, Decimal("0.00"))

    def test_mpf_rate_and_fiscal_year_caps(self):
        self.assertEqual(mpf(RATES, Decimal("150000"), date(2026, 9, 30)), Decimal("519.60"))
        # FY2026 vs FY2027 maximum - same goods, one day apart
        self.assertEqual(mpf(RATES, Decimal("1000000"), date(2026, 9, 30)), Decimal("651.50"))
        self.assertEqual(mpf(RATES, Decimal("1000000"), date(2026, 10, 1)), Decimal("670.86"))
        self.assertEqual(mpf(RATES, Decimal("100"), date(2026, 10, 1)), Decimal("34.58"))

    def test_hmf(self):
        self.assertEqual(hmf(RATES, Decimal("150000"), date(2026, 9, 30)), Decimal("187.50"))

    def test_missing_rate_stops_instead_of_guessing(self):
        with self.assertRaises(RateNotFound):
            duty(RATES, "8517.62.0090", Decimal("1000"), date(2026, 9, 30), "VN")

    def test_additional_duty_respects_window_and_origin(self):
        # Illustrative programme, NOT a real tariff: 10% on 8471 from origin XX in a 3-day window.
        t = RateTable(
            RATES.entries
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
        self.assertEqual(inside.total_duty, Decimal("100.00"))
        self.assertEqual(outside.total_duty, Decimal("0.00"))
        self.assertEqual(other.total_duty, Decimal("0.00"))


class TestDemurrage(unittest.TestCase):
    def test_scenario_numbers(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 7))
        self.assertEqual(r.last_free_day, date(2026, 10, 2))
        self.assertEqual(r.chargeable_days, 5)
        self.assertEqual(r.total, Decimal("1000.00"))  # 4 x 175 + 1 x 300
        self.assertEqual(r.next_day_rate, Decimal("300"))

    def test_no_charge_within_free_time(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 2))
        self.assertEqual(r.total, Decimal("0.00"))

    def test_pickup_stops_the_clock(self):
        r = demurrage(rule(), date(2026, 9, 28), date(2026, 10, 30), picked_up=date(2026, 10, 4))
        self.assertEqual(r.chargeable_days, 2)
        self.assertEqual(r.total, Decimal("350.00"))

    def test_weekends_excluded_when_contract_says_so(self):
        # Discharged Fri 2 Oct 2026; free days Mon 5 - Thu 8; first charge Fri 9
        r = rule(exclude_weekends=True)
        self.assertEqual(last_free_day(r, date(2026, 10, 2)), date(2026, 10, 8))

    def test_discharge_day_counts_variant(self):
        self.assertEqual(
            last_free_day(rule(starts="discharge_day"), date(2026, 9, 28)), date(2026, 10, 1)
        )


class TestReconcile(unittest.TestCase):
    def docs(self):
        return [
            Document.from_json(json.loads(p.read_text()))
            for p in sorted((SCEN / "documents").glob("*.json"))
        ]

    def test_finds_weight_and_hts_issues_only(self):
        ids = {f.rule_id for f in reconcile(self.docs())}
        self.assertIn("WEIGHT_VARIANCE", ids)
        self.assertIn("HTS_MISMATCH", ids)
        self.assertNotIn("CONSIGNEE_MISMATCH", ids)  # punctuation/case differences are normalised
        self.assertNotIn("CONTAINER_MISMATCH", ids)  # spaced format normalised

    def test_every_finding_has_evidence(self):
        for f in reconcile(self.docs()):
            self.assertTrue(f.evidence, f.rule_id)

    def test_transposition_hint(self):
        self.assertTrue(looks_transposed(Decimal("1840"), Decimal("1480")))
        self.assertFalse(looks_transposed(Decimal("1840"), Decimal("1850")))


class TestTariffTreeSearch(unittest.TestCase):
    tree = load_tree(DATA / "tariff_tree_subset.json")

    def facts(self):
        p = json.loads((SCEN / "product_facts.json").read_text())
        return ProductFacts(p["description"], p["attributes"])

    def test_server_classified_as_processing_unit(self):
        res = search(self.tree, self.facts())
        self.assertEqual(res.candidates[0].code, "8471.50.0150")
        path = [c for c, _ in res.candidates[0].path]
        self.assertEqual(path, ["84", "8471", "8471.50.01", "8471.50.0150"])

    def test_laptop_code_rejected_with_reasons(self):
        res = search(self.tree, self.facts())
        why = dict(res.rejected)["8471.30.0100"]
        self.assertIn("unit_weight_kg=46 exceeds max 10", why)

    def test_laptop_goes_to_8471_30(self):
        f = ProductFacts(
            "Portable laptop notebook computer with keyboard and display",
            {"portable": True, "unit_weight_kg": 1.6, "has_keyboard": True, "has_display": True},
        )
        self.assertEqual(search(self.tree, f).candidates[0].code, "8471.30.0100")

    def test_llm_navigator_plugs_in_and_invented_codes_are_ignored(self):
        def fake_llm(prompt: str) -> str:
            if "Current node: HTS" in prompt:
                return json.dumps({"choices": [{"code": "84", "reason": "machines"}]})
            if "Current node: 84 " in prompt:
                return json.dumps(
                    {
                        "choices": [
                            {"code": "9999", "reason": "invented"},
                            {"code": "8471", "reason": "ADP machines"},
                        ]
                    }
                )
            if "Current node: 8471 " in prompt:
                return json.dumps(
                    {"choices": [{"code": "8471.50.01", "reason": "processing units"}]}
                )
            return json.dumps({"choices": [{"code": "8471.50.0150", "reason": "other"}]})

        res = search(self.tree, self.facts(), navigator=LLMNavigator(fake_llm))
        self.assertEqual(res.candidates[0].code, "8471.50.0150")

    def test_constraints_override_the_llm(self):
        def stubborn_llm(prompt: str) -> str:  # keeps insisting on the laptop code
            if "Current node: HTS" in prompt:
                return json.dumps({"choices": [{"code": "84", "reason": ""}]})
            if "Current node: 84 " in prompt:
                return json.dumps({"choices": [{"code": "8471", "reason": ""}]})
            return json.dumps({"choices": [{"code": "8471.30.0100", "reason": "laptop"}]})

        res = search(self.tree, self.facts(), navigator=LLMNavigator(stubborn_llm))
        self.assertNotIn("8471.30.0100", [c.code for c in res.candidates])


class TestDDInvoice(unittest.TestCase):
    def test_scenario_invoice_defects(self):
        inv = json.loads((SCEN / "dd_invoice.json").read_text())
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        self.assertFalse(res.enforceable)
        self.assertEqual(res.recomputed_total, Decimal("1000.00"))
        self.assertTrue(any("FMC" in d for d in res.defects))
        self.assertEqual(res.dispute_by, date(2026, 11, 6))

    def test_late_invoice_unenforceable(self):
        inv = json.loads((SCEN / "dd_invoice.json").read_text())
        inv.update(
            fmc_compliance_statement="Consistent with 46 CFR 541",
            free_time_days=4,
            charge_start="2026-10-03",
            total_amount_usd="1000.00",
            invoice_date="2026-11-20",
        )
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        self.assertEqual(len(res.defects), 1)
        self.assertIn("limit 30", res.defects[0])
        self.assertFalse(res.enforceable)

    def test_clean_invoice(self):
        inv = json.loads((SCEN / "dd_invoice.json").read_text())
        inv.update(
            fmc_compliance_statement="Consistent with 46 CFR 541",
            free_time_days=4,
            charge_start="2026-10-03",
            total_amount_usd="1000.00",
        )
        res = check_invoice(inv, rule(), date(2026, 9, 28))
        self.assertEqual(res.defects, [])
        self.assertTrue(res.enforceable)


class TestAudit(unittest.TestCase):
    def test_tamper_is_detected(self):
        log = AuditLog(clock=lambda: "2026-10-07T00:00:00Z")
        log.append("C1", "a", "x", {"amount": Decimal("10.00")})
        log.append("C1", "b", "y", {"ok": True})
        self.assertEqual(log.verify(), (True, None))
        log.entries[0]["data"]["amount"] = "1.00"
        self.assertEqual(log.verify(), (False, 1))


if __name__ == "__main__":
    unittest.main()

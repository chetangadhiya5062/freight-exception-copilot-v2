"""End-to-end workflow tests: state machine, approval rules, idempotency, verification."""

import copy
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from freight_exceptions.models import ExtractedField
from freight_exceptions.workflow import (
    ApprovalError,
    Case,
    InvalidTransition,
    MockToolServer,
    State,
    approve,
    execute,
    investigate,
    load_scenario,
    propose,
    verify,
)


@pytest.fixture
def scenario(scenario_dir):
    return load_scenario(scenario_dir)


@pytest.fixture
def case(scenario, rates, data_dir):
    c = Case("CASE-T", scenario["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(c, scenario, rates, data_dir / "tariff_tree_subset.json", date(2026, 10, 7))
    propose(c, scenario)
    return c


def idx(case, action_type):
    return [a.action_type for a in case.proposal.actions].index(action_type)


def test_reaches_awaiting_approval_with_expected_actions(case):
    assert case.state == State.AWAITING_APPROVAL
    types = [a.action_type for a in case.proposal.actions]
    assert types == [
        "request_bl_correction",
        "correct_entry_classification",
        "send_dd_dispute",
        "update_erp_status",
    ]
    assert str(case.proposal.money_at_risk["demurrage_accrued"]) == "1000.00"


def test_customs_action_needs_licensed_broker(case):
    i = idx(case, "correct_entry_classification")
    with pytest.raises(ApprovalError):
        approve(case, i, "alice", "coordinator")
    with pytest.raises(ApprovalError):
        approve(case, i, "bob", "licensed_broker")  # no licence id
    approve(case, i, "bob", "licensed_broker", licence_id="BRK-1")


def test_payload_change_after_approval_is_refused(case):
    i = idx(case, "update_erp_status")
    approve(case, i, "alice", "coordinator")
    case.proposal.actions[i].payload["status"] = "CLEARED"  # tampering
    with pytest.raises(ApprovalError):
        execute(case, MockToolServer())


def test_timeout_after_write_never_duplicates(case):
    for i, a in enumerate(case.proposal.actions):
        approve(
            case,
            i,
            "x",
            a.required_role,
            licence_id="BRK-1" if a.risk == "regulated_write" else None,
        )
    tools = MockToolServer(timeout_after_apply={"send_dd_dispute"})
    execute(case, tools)
    assert len(tools.applied) == 4  # exactly one write per action
    assert (
        case.executions[idx(case, "send_dd_dispute")]["status"] == "applied_confirmed_after_timeout"
    )
    verify(case, tools)
    assert case.state == State.RESOLVED
    assert case.audit.verify()[0]


def test_replaying_execution_is_idempotent(case):
    approve(case, idx(case, "update_erp_status"), "alice", "coordinator")
    tools = MockToolServer()
    execute(case, tools)
    key = next(iter(case.executions.values()))["key"]
    again = tools.execute(
        "update_erp_status", case.proposal.actions[idx(case, "update_erp_status")].payload, key
    )
    assert again["status"] == "already_applied"
    assert len(tools.applied) == 1


T0 = datetime(2026, 10, 7, 9, 0, tzinfo=timezone.utc)


def test_reject_after_approve_revokes_it(case):
    i = idx(case, "update_erp_status")
    approve(case, i, "alice", "coordinator", decided_at=T0)
    approve(case, i, "alice", "coordinator", "reject", decided_at=T0 + timedelta(minutes=1))
    tools = MockToolServer()
    with pytest.raises(ApprovalError, match="nothing approved"):
        execute(case, tools)
    assert tools.calls == [] and case.state == State.AWAITING_APPROVAL


def test_approve_after_reject_allows_the_write(case):
    i = idx(case, "update_erp_status")
    approve(case, i, "alice", "coordinator", "reject", decided_at=T0)
    approve(case, i, "alice", "coordinator", decided_at=T0 + timedelta(minutes=1))
    tools = MockToolServer()
    execute(case, tools)
    assert len(tools.applied) == 1


def test_latest_decision_is_by_time_not_list_order(case):
    i, j = idx(case, "update_erp_status"), idx(case, "send_dd_dispute")
    approve(case, i, "alice", "coordinator", "reject", decided_at=T0 + timedelta(minutes=5))
    approve(case, i, "alice", "coordinator", decided_at=T0)
    approve(case, j, "fay", "finance", decided_at=T0 + timedelta(minutes=5))
    approve(case, j, "fay", "finance", "reject", decided_at=T0)
    tools = MockToolServer()
    execute(case, tools)
    assert [t for t, _ in tools.calls] == ["send_dd_dispute"]


def test_same_time_later_id_wins(case):
    i = idx(case, "update_erp_status")
    approve(case, i, "alice", "coordinator", decided_at=T0)
    approve(case, i, "alice", "coordinator", "reject", decided_at=T0)
    with pytest.raises(ApprovalError, match="nothing approved"):
        execute(case, MockToolServer())


def test_unknown_decision_is_refused(case):
    before = len(case.audit.entries)
    with pytest.raises(ApprovalError, match="decision"):
        approve(case, idx(case, "update_erp_status"), "alice", "coordinator", "maybe")
    assert case.approvals == [] and len(case.audit.entries) == before


def test_naive_decision_time_is_refused(case):
    with pytest.raises(ApprovalError, match="timezone"):
        approve(
            case,
            idx(case, "update_erp_status"),
            "a",
            "coordinator",
            decided_at=datetime(2026, 1, 1),
        )


def test_one_bad_hash_among_approvals_writes_nothing(case):
    i, j = idx(case, "update_erp_status"), idx(case, "send_dd_dispute")
    approve(case, i, "alice", "coordinator")
    approve(case, j, "fay", "finance")
    case.proposal.actions[j].payload["amount"] = "1.00"  # tampering with the later action
    tools = MockToolServer()
    with pytest.raises(ApprovalError, match="changed after approval"):
        execute(case, tools)
    assert tools.calls == [] and case.executions == {}
    assert case.state == State.AWAITING_APPROVAL


def test_illegal_transition(case):
    with pytest.raises(InvalidTransition):
        case.move(State.RESOLVED)


def test_missing_document_waits(scenario, rates, data_dir):
    scenario["documents"] = [d for d in scenario["documents"] if d.doc_type != "house_bl"]
    c = Case("CASE-W", "ZXOU8849202", "CUSTOMS_HOLD")
    investigate(c, scenario, rates, data_dir / "tariff_tree_subset.json", date(2026, 10, 7))
    assert c.state == State.WAITING_DOCS
    assert c.context["missing_docs"] == ["house_bl"]


def test_classification_uses_the_tree_in_force_on_the_entry_date(
    scenario, rates, data_dir, tmp_path
):
    """The tree search is dated by the entry date: a code that ended before it is not offered."""
    entry_date = scenario["shipment"]["entry_date"]
    tree = json.loads((data_dir / "tariff_tree_subset.json").read_text(encoding="utf-8"))

    def mark(node):
        if node["code"] == "8471.50.0150":
            node["valid_to"] = (date.fromisoformat(entry_date) - timedelta(days=1)).isoformat()
        for c in node.get("children", []):
            mark(c)

    def classified(path):
        c = Case("CASE-D", scenario["shipment"]["container_no"], "CUSTOMS_HOLD")
        investigate(c, scenario, rates, path, date(2026, 10, 7))
        return [x.code for x in c.context["classification"].candidates]

    assert "8471.50.0150" in classified(data_dir / "tariff_tree_subset.json")
    mark(tree["root"])
    ended = tmp_path / "tree.json"
    ended.write_text(json.dumps(tree), encoding="utf-8")
    assert "8471.50.0150" not in classified(ended)


# ------------------------------------------------------------------ R3a: pickup, HTS, dates


def run_case(scenario, rates, data_dir, as_of=date(2026, 10, 7), do_propose=False):
    c = Case("CASE-R3A", scenario["shipment"]["container_no"], "CUSTOMS_HOLD")
    investigate(c, scenario, rates, data_dir / "tariff_tree_subset.json", as_of)
    if do_propose and c.state == State.INVESTIGATING:
        propose(c, scenario)
    return c


def with_gate_out(scenario, *stamps, tz="America/Los_Angeles"):
    sc = copy.deepcopy(scenario)
    if tz is None:
        sc["shipment"].pop("terminal_tz", None)
    else:
        sc["shipment"]["terminal_tz"] = tz
    for i, at in enumerate(stamps, 1):
        sc["events"].append(
            {
                "source": "TERMINAL_GATE",
                "source_msg_id": f"GATE-{i}",
                "event": "GATE_OUT",
                "occurred_at": at,
                "container_no": sc["shipment"]["container_no"],
            }
        )
    return sc


class TestPickup:
    """B22: a gate-out stops demurrage; the local date is never guessed (ADR-029)."""

    def test_no_gate_out_changes_nothing(self, scenario, rates, data_dir):
        c = run_case(scenario, rates, data_dir)
        assert c.context["picked_up"] is None
        assert c.context["money"]["demurrage_accrued"] == Decimal("1000.00")

    def test_gate_out_stops_the_clock_and_the_pickup_day_is_charged(
        self, scenario, rates, data_dir
    ):
        sc = with_gate_out(scenario, "2026-10-04T10:00:00-07:00")
        c = run_case(sc, rates, data_dir)
        assert c.state == State.INVESTIGATING
        assert c.context["picked_up"] == date(2026, 10, 4)
        assert c.context["money"]["demurrage_accrued"] == Decimal("350.00")  # 3 and 4 Oct
        assert c.context["demurrage"].breakdown[-1][0] == date(2026, 10, 4)

    def test_the_invoice_is_recomputed_to_the_pickup(self, scenario, rates, data_dir):
        sc = with_gate_out(scenario, "2026-10-04T10:00:00-07:00")
        dd = run_case(sc, rates, data_dir).context["dd_check"]
        assert dd.recomputed_total == Decimal("350.00")
        assert any(
            d.startswith("Billed USD 1300.00 but contract gives USD 350.00") for d in dd.defects
        )

    def test_the_local_date_comes_from_the_terminal_zone(self, scenario, rates, data_dir):
        # 05:00 UTC on 4 Oct is 22:00 on 3 Oct in Los Angeles
        sc = with_gate_out(scenario, "2026-10-04T05:00:00+00:00")
        c = run_case(sc, rates, data_dir)
        assert c.context["picked_up"] == date(2026, 10, 3)
        assert c.context["money"]["demurrage_accrued"] == Decimal("175.00")

    def test_two_gate_outs_on_one_local_day_are_one_pickup(self, scenario, rates, data_dir):
        sc = with_gate_out(scenario, "2026-10-04T08:00:00-07:00", "2026-10-04T10:00:00-07:00")
        c = run_case(sc, rates, data_dir)
        assert c.context["picked_up"] == date(2026, 10, 4)

    @pytest.mark.parametrize(
        "stamps, tz, why",
        [
            (("2026-10-04T10:00:00",), "America/Los_Angeles", "UTC offset"),
            (("2026-10-04T10:00:00-07:00",), None, "terminal_tz"),
            (("2026-10-04T10:00:00-07:00",), "Mars/Olympus", "terminal_tz"),
            (
                ("2026-10-04T10:00:00-07:00", "2026-10-05T10:00:00-07:00"),
                "America/Los_Angeles",
                "conflicting",
            ),
            (("not a time",), "America/Los_Angeles", "occurred_at"),
        ],
    )
    def test_an_unknown_date_escalates_instead_of_guessing(
        self, scenario, rates, data_dir, stamps, tz, why
    ):
        sc = with_gate_out(scenario, *stamps, tz=tz)
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED
        assert why in c.context["pickup_error"]
        assert "money" not in c.context  # no amount was computed on a guessed date


class TestDeclaredHts:
    """B23: the declared code is document text; its spelling must not decide the rate."""

    @staticmethod
    def declared(sc, value):
        entry = next(d for d in sc["documents"] if d.doc_type == "entry_summary_draft")
        old = entry.fields["hts_code"]
        if value is None:
            del entry.fields["hts_code"]
        else:
            entry.fields["hts_code"] = ExtractedField("hts_code", value, old.evidence)

    def test_undotted_declared_code_finds_the_same_rate(self, scenario, rates, data_dir):
        base = run_case(copy.deepcopy(scenario), rates, data_dir)
        sc = copy.deepcopy(scenario)
        self.declared(sc, "8471500150")
        c = run_case(sc, rates, data_dir)
        assert c.state == State.INVESTIGATING and "rate_error" not in c.context
        assert c.context["money"]["duty_as_declared"] == base.context["money"]["duty_as_declared"]

    def test_missing_declared_code_escalates(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        self.declared(sc, None)
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED
        assert "declared HTS" in c.context["rate_error"]

    def test_short_declared_code_escalates_with_no_rate(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        self.declared(sc, "8471.50")
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED and "10-digit" in c.context["rate_error"]


class TestContractGaps:
    """B11 and B12 through the workflow: a bad contract escalates, a closed tier is fine."""

    def test_closed_last_tier_gives_a_total_and_no_next_day_rate(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        sc["contract"]["free_time"]["tiers"] = [{"from_day": 1, "to_day": 5, "rate_per_day": "175"}]
        c = run_case(sc, rates, data_dir)  # days 1 to 5 charged (3 to 7 Oct)
        assert c.state == State.INVESTIGATING
        assert c.context["money"]["demurrage_accrued"] == Decimal("875.00")
        assert "demurrage_next_day" not in c.context["money"]

    def test_a_charged_day_without_a_tier_escalates(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        sc["contract"]["free_time"]["tiers"] = [{"from_day": 1, "to_day": 2, "rate_per_day": "175"}]
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED and "day 3" in c.context["rate_error"]

    def test_a_contract_without_starts_escalates(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        del sc["contract"]["free_time"]["starts"]
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED and "starts" in c.context["contract_error"]


class TestDisputeDate:
    """B26: a missing invoice date is null in the carrier payload, never the text "None"."""

    @staticmethod
    def dispute(c):
        return next(a for a in c.proposal.actions if a.action_type == "send_dd_dispute")

    def test_golden_payload_keeps_the_iso_date(self, scenario, rates, data_dir):
        c = run_case(scenario, rates, data_dir, do_propose=True)
        assert self.dispute(c).payload["dispute_by"] == "2026-11-06"

    def test_missing_invoice_date_is_null_and_an_open_question(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        sc["dd_invoice"]["invoice_date"] = None
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert self.dispute(c).payload["dispute_by"] is None
        assert "None" not in json.dumps(self.dispute(c).payload)
        assert any("dispute deadline unknown" in q for q in c.proposal.open_questions)


def test_report_says_unknown_instead_of_none(scenario, rates, data_dir):
    from freight_exceptions.cli import render

    sc = copy.deepcopy(scenario)
    sc["contract"]["free_time"]["tiers"] = [{"from_day": 1, "to_day": 5, "rate_per_day": "175"}]
    sc["dd_invoice"]["invoice_date"] = None
    report = render(run_case(sc, rates, data_dir, do_propose=True))
    assert "each further day costs no contract rate." in report
    assert "dispute by unknown" in report
    assert "None" not in report.split("## Money")[1].split("## Assumptions")[0]


class TestBlCorrection:
    """B2: ask the carrier to correct the B/L only when the B/L is the odd value out."""

    @staticmethod
    def weights(sc, **by_type):
        for d in sc["documents"]:
            if d.doc_type in by_type:
                old = d.fields["gross_weight_kg"]
                d.fields["gross_weight_kg"] = ExtractedField(
                    "gross_weight_kg", by_type[d.doc_type], old.evidence
                )

    @staticmethod
    def types(c):
        return [a.action_type for a in c.proposal.actions]

    def test_golden_still_corrects_the_bl(self, scenario, rates, data_dir):
        c = run_case(copy.deepcopy(scenario), rates, data_dir, do_propose=True)
        action = next(a for a in c.proposal.actions if a.action_type == "request_bl_correction")
        assert action.payload["current"] == "1480" and action.payload["requested"] == "1840"

    def test_bl_agrees_with_packing_list_so_the_invoice_is_odd(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        self.weights(sc, commercial_invoice=1480, house_bl=1840)  # PL 1840, invoice 1480, B/L 1840
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert [f.rule_id for f in c.findings].count("WEIGHT_VARIANCE") == 1
        assert "request_bl_correction" not in self.types(c)
        assert any("which document is wrong" in q for q in c.proposal.open_questions)

    def test_all_three_weights_differ_so_nobody_is_odd(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        self.weights(sc, commercial_invoice=2400)  # PL 1840, invoice 2400, B/L 1480
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert "request_bl_correction" not in self.types(c)
        assert any("which document is wrong" in q for q in c.proposal.open_questions)

    def test_without_the_invoice_weight_two_documents_cannot_name_the_odd_one(
        self, scenario, rates, data_dir
    ):
        sc = copy.deepcopy(scenario)
        inv = next(d for d in sc["documents"] if d.doc_type == "commercial_invoice")
        del inv.fields["gross_weight_kg"]  # only PL 1840 and B/L 1480 remain
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert "WEIGHT_VARIANCE" in [f.rule_id for f in c.findings]
        assert "request_bl_correction" not in self.types(c)


class TestHtsAction:
    """B3 and B17: a classification write needs a different code and a candidate with evidence."""

    @staticmethod
    def set_hts(sc, doc_type, value):
        d = next(d for d in sc["documents"] if d.doc_type == doc_type)
        d.fields["hts_code"] = ExtractedField("hts_code", value, d.fields["hts_code"].evidence)

    @staticmethod
    def types(c):
        return [a.action_type for a in c.proposal.actions]

    def test_golden_keeps_the_classification_action(self, scenario, rates, data_dir):
        c = run_case(copy.deepcopy(scenario), rates, data_dir, do_propose=True)
        action = next(
            a for a in c.proposal.actions if a.action_type == "correct_entry_classification"
        )
        assert action.payload["from_hts"] == "8471.30.0100"
        assert action.payload["to_hts"] == "8471.50.0150"

    def test_wrong_invoice_code_and_right_entry_code_changes_nothing(
        self, scenario, rates, data_dir
    ):
        sc = copy.deepcopy(scenario)
        self.set_hts(sc, "commercial_invoice", "8471.30.0100")
        self.set_hts(sc, "entry_summary_draft", "8471.50.0150")
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert "HTS_MISMATCH" in [f.rule_id for f in c.findings]
        assert "correct_entry_classification" not in self.types(c)

    def test_same_code_written_differently_is_the_same_code(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        self.set_hts(sc, "commercial_invoice", "8471.30.0100")
        self.set_hts(sc, "entry_summary_draft", "8471500150")
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert "correct_entry_classification" not in self.types(c)

    def test_a_best_candidate_with_score_zero_is_never_proposed(self, scenario, rates, data_dir):
        c = run_case(copy.deepcopy(scenario), rates, data_dir)
        c.context["classification"].candidates[0].score = 0.0
        propose(c, copy.deepcopy(scenario))
        assert "correct_entry_classification" not in self.types(c)

    def test_a_product_that_matches_nothing_has_no_candidate(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        sc["product"]["description"] = "frozen boneless chicken"
        c = run_case(sc, rates, data_dir, do_propose=True)
        assert c.state == State.ESCALATED  # no usable candidate: escalate, never guess (ADR-029)
        assert "No tariff candidate" in c.context["classification_error"]
        assert c.context["classification"].candidates == []
        assert "money" not in c.context
        assert c.proposal is None
        assert (
            next(e for e in c.audit.entries if e["event"] == "bm25_search")["data"]["candidates"]
            == []
        )


class TestRatesUsed:
    """B9: the `computed` audit entry names the rate row behind every figure."""

    @staticmethod
    def computed(c):
        return next(e["data"] for e in c.audit.entries if e["event"] == "computed")

    def test_each_figure_names_its_rate_key_valid_from_and_source(self, scenario, rates, data_dir):
        data = self.computed(run_case(scenario, rates, data_dir))
        used = data["rates_used"]
        assert used["duty_as_declared"] == [
            {
                "key": "duty:8471.30.0100",
                "valid_from": "2026-01-01",
                "source": "USITC HTS 8471.30.01 general rate: Free",
            }
        ]
        assert used["duty_as_proposed"] == [
            {
                "key": "duty:8471.50.0150",
                "valid_from": "2026-01-01",
                "source": "USITC HTS 8471.50.01 general rate: Free",
            }
        ]
        assert used["mpf"] == [
            {"key": "fee:MPF", "valid_from": "2025-10-01", "source": "CBP user fees FY2026"}
        ]
        assert used["hmf"][0]["key"] == "fee:HMF" and used["hmf"][0]["valid_from"] == "2000-01-01"
        assert data["duty_as_declared"] == "0.00"  # the money keys are unchanged

    def test_additional_duties_are_listed_after_the_base_rate(self, scenario, rates, data_dir):
        from freight_exceptions.rates import RateEntry, RateTable

        extra = RateEntry(
            "addl:P1:8471", Decimal("0.1"), date(2026, 1, 1), None, None, None, ("VN",), "test"
        )
        table = RateTable([*rates.entries, extra])  # the shared fixture is not touched
        used = self.computed(run_case(scenario, table, data_dir))["rates_used"]
        assert [r["key"] for r in used["duty_as_declared"]] == ["duty:8471.30.0100", "addl:P1:8471"]
        assert used["duty_as_declared"][1] == {
            "key": "addl:P1:8471",
            "valid_from": "2026-01-01",
            "source": "test",
        }

    def test_no_proposed_rate_when_there_is_no_candidate(self, scenario, rates, data_dir):
        sc = copy.deepcopy(scenario)
        sc["product"]["description"] = "frozen boneless chicken"
        c = run_case(sc, rates, data_dir)
        assert c.state == State.ESCALATED  # R6: no candidate escalates before any rate is used
        assert "computed" not in [e["event"] for e in c.audit.entries]


class TestBm25Classification:
    """R6 (ADR-028): investigate ranks with BM25, then applies the legal-note check."""

    GOLDEN_REJECTED = {
        "8471.30.0100": (
            "portable=False but 8471.30.0100 requires True; "
            "unit_weight_kg=46 exceeds max 10 for 8471.30.0100; "
            "has_keyboard=False but 8471.30.0100 requires True; "
            "has_display=False but 8471.30.0100 requires True"
        ),
        "8471.50.0110": "has_crt=False but 8471.50.0110 requires True",
    }

    def test_investigate_ranks_with_bm25(self, scenario, rates, data_dir):
        from freight_exceptions.retrieval import rank_bm25
        from freight_exceptions.tariff_tree import load_tree

        c = run_case(copy.deepcopy(scenario), rates, data_dir)
        sr = c.context["classification"]
        ranked = rank_bm25(
            load_tree(data_dir / "tariff_tree_subset.json"),
            scenario["product"]["description"],
            date.fromisoformat(scenario["shipment"]["entry_date"]),
        )
        rejected = {code for code, _ in sr.rejected}
        assert [x.code for x in sr.candidates] == [r for r in ranked if r not in rejected]
        assert "bm25_search" in [e["event"] for e in c.audit.entries]

    def test_golden_rejected_keeps_the_legal_note_reasons(self, scenario, rates, data_dir):
        c = run_case(copy.deepcopy(scenario), rates, data_dir)
        assert dict(c.context["classification"].rejected) == self.GOLDEN_REJECTED
        assert c.context["classification"].candidates[0].code == "8471.50.0150"

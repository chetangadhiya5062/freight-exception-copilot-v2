"""Edge cases for settlement and rates. Every expected value is computed by hand.

Rates built in these tests are illustrative, NOT real tariffs.
"""

from datetime import date
from decimal import Decimal

import pytest

from freight_exceptions import settlement
from freight_exceptions.rates import RateEntry, RateNotFound, RateTable, hts10
from freight_exceptions.settlement import (
    FreeTimeRule,
    FreeTimeStart,
    Tier,
    demurrage,
    duty,
    hmf,
    last_free_day,
    mpf,
    rate_for_day,
)


def rule(**kw):
    base = dict(
        free_days=4,
        tiers=[Tier(1, 4, Decimal("175")), Tier(5, None, Decimal("300"))],
        starts=FreeTimeStart.DAY_AFTER_DISCHARGE,
    )
    base.update(kw)
    return FreeTimeRule(**base)


class TestFreeTimeBoundary:
    # Discharge Mon 28 Sep 2026; free days 29, 30 Sep, 1, 2 Oct -> LFD Fri 2 Oct 2026
    DISCHARGE = date(2026, 9, 28)

    def test_as_of_last_free_day_is_free(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 2))
        assert r.chargeable_days == 0
        assert r.total == Decimal("0.00")  # no chargeable days
        assert r.next_day_rate == Decimal("175")  # day 1 is in tier 1-4

    def test_first_day_after_last_free_day_is_charged(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 3))
        assert r.chargeable_days == 1
        assert r.total == Decimal("175.00")  # 1 x 175

    def test_pickup_on_last_free_day_costs_nothing(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 30), picked_up=date(2026, 10, 2))
        assert r.total == Decimal("0.00")  # clock stops on the LFD

    def test_tier_switches_between_day_4_and_day_5(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 6))
        assert r.total == Decimal("700.00")  # 3, 4, 5, 6 Oct = 4 x 175
        assert r.next_day_rate == Decimal("300")  # day 5 is in tier 5+
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 7))
        assert r.breakdown[4] == (date(2026, 10, 7), Decimal("300"))  # day 5 = 7 Oct
        assert r.total == Decimal("1000.00")  # 4 x 175 + 1 x 300


class TestLeapDay:
    def test_last_free_day_counts_feb_29(self):
        # Sat 26 Feb 2028; weekends count: Sun 27, Mon 28, Tue 29, Wed 1 Mar
        assert last_free_day(rule(), date(2028, 2, 26)) == date(2028, 3, 1)

    def test_last_free_day_weekends_excluded(self):
        # Sat 26 Feb 2028; Sun 27 skipped; Mon 28, Tue 29, Wed 1, Thu 2 Mar
        assert last_free_day(rule(exclude_weekends=True), date(2028, 2, 26)) == date(2028, 3, 2)

    def test_charges_across_feb_29(self):
        # Thu 24 Feb 2028; free 25, 26, 27, 28 -> LFD Mon 28 Feb
        r = demurrage(rule(), date(2028, 2, 24), date(2028, 3, 1))
        assert r.last_free_day == date(2028, 2, 28)
        assert [d for d, _ in r.breakdown] == [date(2028, 2, 29), date(2028, 3, 1)]
        assert r.total == Decimal("350.00")  # 29 Feb + 1 Mar = 2 x 175


class TestDaysThatDoNotCount:
    def test_weekend_inside_charge_period_is_skipped(self):
        # Fri 2 Oct 2026, weekends excluded -> LFD Thu 8 Oct; Sat 10 and Sun 11 skipped
        r = demurrage(rule(exclude_weekends=True), date(2026, 10, 2), date(2026, 10, 12))
        assert [d for d, _ in r.breakdown] == [date(2026, 10, 9), date(2026, 10, 12)]
        assert r.total == Decimal("350.00")  # Fri 9 + Mon 12 = 2 x 175

    def test_holiday_inside_charge_period_is_skipped(self):
        # Mon 28 Sep 2026 -> LFD Fri 2 Oct; holiday Sun 4 Oct (synthetic) skipped
        r = demurrage(
            rule(holidays=frozenset({date(2026, 10, 4)})), date(2026, 9, 28), date(2026, 10, 5)
        )
        assert r.chargeable_days == 2  # 3 and 5 Oct
        assert r.total == Decimal("350.00")  # 2 x 175

    def test_holiday_inside_free_time_extends_it(self):
        # Mon 28 Sep 2026; holiday 30 Sep (synthetic); free 29 Sep, 1, 2, 3 Oct
        r = rule(holidays=frozenset({date(2026, 9, 30)}))
        assert last_free_day(r, date(2026, 9, 28)) == date(2026, 10, 3)


class TestRateChangeMidPeriod:
    @staticmethod
    def table(second_from):
        return RateTable(
            [
                RateEntry("fee:HMF", Decimal("0.00125"), date(2026, 3, 1), date(2026, 3, 15)),
                RateEntry("fee:HMF", Decimal("0.0015"), second_from, None),
            ]
        )

    def test_old_rate_on_last_day_new_rate_on_first_day(self):
        t = self.table(date(2026, 3, 16))
        assert hmf(t, Decimal("1000"), date(2026, 3, 15)) == Decimal("1.25")  # 1000 x 0.00125
        assert hmf(t, Decimal("1000"), date(2026, 3, 16)) == Decimal("1.50")  # 1000 x 0.0015

    def test_gap_between_windows_stops(self):
        t = RateTable(
            [
                RateEntry("fee:HMF", Decimal("0.00125"), date(2026, 3, 1), date(2026, 3, 14)),
                RateEntry("fee:HMF", Decimal("0.0015"), date(2026, 3, 16), None),
            ]
        )
        with pytest.raises(RateNotFound):
            hmf(t, Decimal("1000"), date(2026, 3, 15))

    def test_overlapping_windows_are_ambiguous(self):
        t = self.table(date(2026, 3, 15))
        with pytest.raises(RateNotFound, match="Ambiguous"):
            hmf(t, Decimal("1000"), date(2026, 3, 15))


class TestMissingRate:
    def test_mpf_before_first_window(self, rates):
        with pytest.raises(RateNotFound):
            mpf(rates, Decimal("1000"), date(2025, 9, 30))  # first MPF window starts 1 Oct 2025

    def test_hmf_on_empty_table(self):
        with pytest.raises(RateNotFound):
            hmf(RateTable([]), Decimal("1000"), date(2026, 3, 1))

    def test_duty_before_code_is_valid(self, rates):
        with pytest.raises(RateNotFound):
            duty(
                rates, "8471.50.0150", Decimal("1000"), date(2025, 12, 31), "VN"
            )  # from 1 Jan 2026


class TestMoneyRules:
    def test_mpf_without_minimum_or_maximum(self):
        t = RateTable([RateEntry("fee:MPF", Decimal("0.003464"), date(2026, 1, 1), None)])
        assert mpf(t, Decimal("100"), date(2026, 3, 1)) == Decimal("0.35")  # 0.3464 -> 0.35
        assert mpf(t, Decimal("1000000"), date(2026, 3, 1)) == Decimal("3464.00")  # no cap

    def test_rounding_is_half_up(self):
        t = RateTable([RateEntry("fee:HMF", Decimal("0.00125"), date(2026, 1, 1), None)])
        assert hmf(t, Decimal("996"), date(2026, 3, 1)) == Decimal(
            "1.25"
        )  # 1.245 -> 1.25, not 1.24

    def test_no_tier_covers_the_day(self):
        r = rule(tiers=[Tier(1, 2, Decimal("175"))])
        with pytest.raises(ValueError, match="day 3"):
            rate_for_day(r, 3)  # tiers end at day 2


class TestZeroFreeDays:
    """B10: free_days = 0 used to walk about 2.9 million days and end in an OverflowError."""

    def test_zero_free_days_charges_from_the_first_day_after_discharge(self):
        r = demurrage(rule(free_days=0), date(2026, 9, 28), date(2026, 9, 30))
        assert r.last_free_day == date(2026, 9, 28)  # the day before the first counted day
        assert [d for d, _ in r.breakdown] == [date(2026, 9, 29), date(2026, 9, 30)]
        assert r.total == Decimal("350.00")  # 2 x 175

    def test_zero_free_days_counting_from_the_discharge_day(self):
        r = rule(free_days=0, starts="discharge_day")
        assert last_free_day(r, date(2026, 9, 28)) == date(2026, 9, 27)
        assert demurrage(r, date(2026, 9, 28), date(2026, 9, 28)).total == Decimal("175.00")

    def test_zero_free_days_skips_weekend_days_when_excluded(self):
        # Fri 2 Oct 2026, weekends excluded: Sat 3 and Sun 4 are not charged, Mon 5 is
        r = demurrage(
            rule(free_days=0, exclude_weekends=True), date(2026, 10, 2), date(2026, 10, 5)
        )
        assert [d for d, _ in r.breakdown] == [date(2026, 10, 5)]
        assert r.total == Decimal("175.00")

    def test_negative_free_days_are_rejected(self):
        with pytest.raises(ValueError, match="free_days"):
            rule(free_days=-1)


class TestClosedLastTier:
    """B11: the total is defined, so a missing rate for the NEXT day must not stop it."""

    CLOSED = [Tier(1, 4, Decimal("175")), Tier(5, 10, Decimal("300"))]

    def test_total_is_computed_and_next_day_rate_is_none(self):
        # LFD 2 Oct; 3 to 12 Oct = days 1 to 10: 4 x 175 + 6 x 300
        r = demurrage(rule(tiers=self.CLOSED), date(2026, 9, 28), date(2026, 10, 12))
        assert r.chargeable_days == 10
        assert r.total == Decimal("2500.00")
        assert r.next_day_rate is None

    def test_next_day_rate_is_still_given_while_a_tier_covers_it(self):
        r = demurrage(rule(tiers=self.CLOSED), date(2026, 9, 28), date(2026, 10, 11))
        assert r.chargeable_days == 9
        assert r.next_day_rate == Decimal("300")  # day 10 is the last covered day

    def test_a_charged_day_without_a_tier_is_a_rate_not_found(self):
        with pytest.raises(RateNotFound, match="day 11"):
            demurrage(rule(tiers=self.CLOSED), date(2026, 9, 28), date(2026, 10, 13))

    def test_tier_gap_is_still_a_value_error(self):
        with pytest.raises(ValueError, match="day 11"):
            demurrage(rule(tiers=self.CLOSED), date(2026, 9, 28), date(2026, 10, 13))


class TestStartIsRequired:
    """B12: a typo or an omission in the free-time start must not change the result silently."""

    TIERS = [{"from_day": 1, "to_day": None, "rate_per_day": "175"}]

    def obj(self, **kw):
        base = {
            "free_days": 4,
            "starts": "day_after_discharge",
            "exclude_weekends": False,
            "tiers": self.TIERS,
        }
        base.update(kw)
        return {k: v for k, v in base.items() if v is not None}

    def test_a_typo_in_starts_is_rejected(self):
        with pytest.raises(ValueError, match="starts"):
            FreeTimeRule.from_json(self.obj(starts="discharge"))
        with pytest.raises(ValueError, match="starts"):
            rule(starts="discharge")

    def test_starts_is_required_in_json(self):
        with pytest.raises(ValueError, match="starts"):
            FreeTimeRule.from_json(self.obj(starts=None))

    def test_exclude_weekends_is_required_in_json(self):
        with pytest.raises(ValueError, match="exclude_weekends"):
            FreeTimeRule.from_json(self.obj(exclude_weekends=None))

    def test_starts_has_no_default(self):
        with pytest.raises(TypeError):
            FreeTimeRule(free_days=4, tiers=[Tier(1, None, Decimal("175"))])

    def test_both_spellings_load_as_the_enum(self):
        a = FreeTimeRule.from_json(self.obj())
        b = FreeTimeRule.from_json(self.obj(starts="discharge_day"))
        assert a.starts is settlement.FreeTimeStart.DAY_AFTER_DISCHARGE
        assert b.starts is settlement.FreeTimeStart.DISCHARGE_DAY
        assert last_free_day(b, date(2026, 9, 28)) == date(2026, 10, 1)


class TestPickupDayBoundary:
    """B22 (ADR-029): the pickup day is a charged day; DISCHARGE 28 Sep, LFD 2 Oct."""

    DISCHARGE = date(2026, 9, 28)

    def test_pickup_on_the_last_free_day_charges_nothing(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 30), picked_up=date(2026, 10, 2))
        assert (r.chargeable_days, r.total, r.breakdown) == (0, Decimal("0.00"), [])

    def test_pickup_on_the_first_charged_day_charges_one_day(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 30), picked_up=date(2026, 10, 3))
        assert r.chargeable_days == 1
        assert r.total == Decimal("175.00")

    def test_the_pickup_day_itself_is_in_the_breakdown(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 30), picked_up=date(2026, 10, 4))
        assert r.breakdown[-1][0] == date(2026, 10, 4)
        assert r.total == Decimal("350.00")  # 3 and 4 Oct

    def test_pickup_before_the_last_free_day_charges_nothing(self):
        r = demurrage(rule(), self.DISCHARGE, date(2026, 10, 30), picked_up=date(2026, 9, 30))
        assert r.chargeable_days == 0


class TestDeclaredHtsIsNormalised:
    """B23: the declared code is read from a document, so its spelling must not pick the rate."""

    @staticmethod
    def table():
        return RateTable([RateEntry("duty:8471.50.0150", Decimal("0.05"), date(2026, 1, 1), None)])

    @pytest.mark.parametrize(
        "written", ["8471.50.0150", "8471500150", " 8471.50.0150 ", "8471.50.01.50", "8471 50 0150"]
    )
    def test_every_spelling_of_the_code_finds_the_same_rate(self, written):
        d = duty(self.table(), written, Decimal("1000"), date(2026, 3, 1), "VN")
        assert d.base_rate == Decimal("0.05")
        assert d.base_duty == Decimal("50.00")
        assert d.hts == "8471.50.0150"

    @pytest.mark.parametrize("written", ["8471.50", "847150015", "84715001500", "8471.50.01A0", ""])
    def test_a_code_that_is_not_ten_digits_raises_rate_not_found(self, written):
        with pytest.raises(RateNotFound, match="10-digit"):
            duty(self.table(), written, Decimal("1000"), date(2026, 3, 1), "VN")

    def test_hts10_form(self):
        assert hts10("8471500150") == "8471.50.0150"

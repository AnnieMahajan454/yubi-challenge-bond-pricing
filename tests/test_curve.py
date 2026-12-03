"""Zero-curve pricing: hand values, QuantLib cross-check, invariants, failures."""

import math
from datetime import date, timedelta
from decimal import Decimal

import pytest
import QuantLib as ql
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondpricer.calendars import BusinessDayConvention as BDC
from bondpricer.calendars import HolidayCalendar
from bondpricer.curve import CurveError, ZeroCurve, curve_dirty_price
from bondpricer.instrument import FixedRateBond
from bondpricer.pricing import PricingError, cash_flows
from test_pricing import bonds


def flat(r, ref=date(2026, 1, 1)):
    return ZeroCurve.from_pillars("flat", ref, [(0.0, r), (50.0, r)])


def test_zero_coupon_on_flat_curve():
    # Zero coupon, 100 face, maturity 2031-01-01 (a Wednesday, no adjustment).
    # 2026-01-01 -> 2031-01-01 = 1826 days (one leap day, 2028-02-29); t = 1826/365.
    # P = 100 * exp(-0.05 * 1826/365)
    b = FixedRateBond("Z", Decimal(100), Decimal(0), 1, date(2021, 1, 1), date(2031, 1, 1), "ACT/365F")
    got = curve_dirty_price(b, date(2026, 1, 1), flat(0.05))
    assert got == pytest.approx(100 * math.exp(-0.05 * 1826 / 365), abs=1e-12)


def test_linear_interpolation_and_flat_ends():
    c = ZeroCurve.from_pillars("c", date(2026, 1, 1), [(3.0, 0.06), (1.0, 0.04)])
    assert c.zero_rate(2.0) == pytest.approx(0.05, abs=1e-15)  # halfway between 4% and 6%
    assert c.zero_rate(1.5) == pytest.approx(0.045, abs=1e-15)
    assert c.zero_rate(0.25) == 0.04 and c.zero_rate(10.0) == 0.06  # flat beyond the pillars


def test_curve_dated_before_settlement_discounts_forward():
    # On a flat curve D(t_i)/D(t_S) = exp(-r (t_i - t_S)): pricing from a curve dated a
    # year earlier gives the same price as a curve dated at settlement.
    b = FixedRateBond("C", Decimal(1000), Decimal("0.06"), 2, date(2024, 1, 15), date(2032, 1, 15), "30/360 US")
    s = date(2026, 6, 15)
    assert curve_dirty_price(b, s, flat(0.055, date(2025, 6, 15))) == pytest.approx(
        curve_dirty_price(b, s, flat(0.055, s)), abs=1e-10
    )


def test_spread_is_a_parallel_shift():
    b = FixedRateBond("C", Decimal(1000), Decimal("0.06"), 2, date(2024, 1, 15), date(2032, 1, 15), "ACT/ACT ICMA")
    s = date(2026, 6, 15)
    assert curve_dirty_price(b, s, flat(0.05, s), spread=0.0125) == pytest.approx(
        curve_dirty_price(b, s, flat(0.0625, s)), abs=1e-10
    )


def test_payment_dates_not_accrual_dates_are_discounted():
    # Coupon accrual end 2027-03-20 is a Saturday; with Monday a holiday it is paid
    # Tuesday 2027-03-23. On a flat curve the discount uses the Tuesday.
    cal = HolidayCalendar.from_dates("h", [date(2027, 3, 22)])
    b = FixedRateBond("P", Decimal(100), Decimal(0), 4, date(2024, 12, 20), date(2027, 3, 20), "ACT/ACT ICMA",
                      BDC.FOLLOWING, cal)
    s = date(2026, 6, 15)
    t = (date(2027, 3, 23) - s).days / 365
    assert curve_dirty_price(b, s, flat(0.04, s)) == pytest.approx(100 * math.exp(-0.04 * t), abs=1e-12)


def test_curve_validation():
    with pytest.raises(CurveError):
        ZeroCurve("x", date(2026, 1, 1), (), ())
    with pytest.raises(CurveError):
        ZeroCurve("x", date(2026, 1, 1), (1.0, 1.0), (0.01, 0.02))
    with pytest.raises(CurveError):
        ZeroCurve("x", date(2026, 1, 1), (-1.0, 1.0), (0.01, 0.02))
    with pytest.raises(CurveError):
        ZeroCurve("x", date(2026, 1, 1), (1.0,), (math.nan,))


def test_curve_starting_after_settlement_is_rejected():
    b = FixedRateBond("C", Decimal(1000), Decimal("0.06"), 2, date(2024, 1, 15), date(2032, 1, 15), "30/360 US")
    with pytest.raises(PricingError, match="cannot discount"):
        curve_dirty_price(b, date(2026, 6, 15), flat(0.05, date(2026, 7, 1)))


# ---------------------------------------------------------------- QuantLib


def qd(d):
    return ql.Date(d.day, d.month, d.year)


@settings(max_examples=150, deadline=None)
@given(
    bonds(),
    st.lists(st.floats(-0.01, 0.12), min_size=2, max_size=6),
    st.floats(-0.01, 0.03),
    st.integers(0, 4000),
)
def test_matches_quantlib_zero_curve(b, rates, spread, settle_offset):
    s = b.issue_date + timedelta(days=settle_offset)
    assume(s < b.maturity_date)
    ref = s - timedelta(days=30)
    # Pillar dates from the curve date out past maturity; first pillar at t = 0
    # because QuantLib's ZeroCurve requires it.
    span = (b.maturity_date - ref).days + 400
    pillar_dates = [ref + timedelta(days=round(span * i / (len(rates) - 1))) for i in range(len(rates))]
    curve = ZeroCurve.from_pillars("q", ref, [((d - ref).days / 365, r) for d, r in zip(pillar_dates, rates)])

    ql.Settings.instance().evaluationDate = qd(s)
    zc = ql.ZeroCurve([qd(d) for d in pillar_dates], rates, ql.Actual365Fixed(), ql.NullCalendar(),
                      ql.Linear(), ql.Continuous)
    zh = ql.YieldTermStructureHandle(zc)
    spreaded = ql.ZeroSpreadedTermStructure(zh, ql.QuoteHandle(ql.SimpleQuote(spread)), ql.Continuous)
    # Same cash flows (amounts already checked against QuantLib elsewhere), paid on
    # the adjusted payment dates of the periods still running at settlement.
    remaining = [c for c in cash_flows(b) if c.accrual_end > s]
    leg = [ql.SimpleCashFlow(float(c.amount) * 100 / float(b.face_value), qd(c.payment_date)) for c in remaining]
    expected = ql.CashFlows.npv(leg, ql.YieldTermStructureHandle(spreaded), True, qd(s), qd(s))
    assert curve_dirty_price(b, s, curve, spread) == pytest.approx(expected, rel=1e-12, abs=1e-10)


@settings(max_examples=100, deadline=None)
@given(bonds(), st.floats(-0.01, 0.1), st.floats(1e-4, 0.05))
def test_price_strictly_decreasing_in_spread(b, r, ds):
    s = b.issue_date
    c = flat(r, s)
    assert curve_dirty_price(b, s, c, ds) < curve_dirty_price(b, s, c, 0.0)

"""Pricing tests: hand-computed values, QuantLib cross-checks, invariants and failures."""

from datetime import date, timedelta
from decimal import Context, Decimal, localcontext

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondpricer import pricing as P
from bondpricer.instrument import FixedRateBond
from bondpricer.schedule import add_months
from qlref import QLBond, stub_reference_differs


class D34(Decimal):
    """Decimal whose arithmetic runs at 40 digits, so hand-written expected values
    are not rounded more coarsely than the library's 34-digit results."""

    def _wrap(op):
        def f(self, other):
            with localcontext(Context(prec=40)):
                return D34(op(Decimal(self), Decimal(other)))
        return f

    __mul__ = _wrap(Decimal.__mul__)
    __truediv__ = _wrap(Decimal.__truediv__)


def bond(dc="30/360 US", rate="0.05", freq=2, issue=date(2024, 1, 15), maturity=date(2029, 1, 15), face=1000, **kw):
    return FixedRateBond("T", Decimal(face), Decimal(rate), freq, issue, maturity, dc, **kw)


# ---------------------------------------------------------------- hand-computed values


def test_two_year_annual_bond_at_issue():
    # 5% annual, 30/360, 2 years, y = 4%, settlement at issue (w = 1):
    #   P = 5/1.04 + 105/1.04^2 = (5*1.04 + 105)/1.0816 = 110.2/1.0816 = 101.886094674556...
    b = bond(rate="0.05", freq=1, issue=date(2024, 1, 1), maturity=date(2026, 1, 1), face=100)
    assert P.dirty_price(b, date(2024, 1, 1), 0.04) == pytest.approx(110.2 / 1.0816, abs=1e-12)
    assert P.accrued_interest(b, date(2024, 1, 1)) == 0


def test_annual_bond_mid_period():
    # Same bond, settlement 2024-07-01: 30/360 days from 2024-01-01 = 180, so accrued
    # fraction = 180/360 = 0.5 and w = 1 - 0.5 = 0.5.
    #   dirty   = 5/1.04^0.5 + 105/1.04^1.5
    #   accrued = 100 * 0.05 * 0.5 = 2.5
    b = bond(rate="0.05", freq=1, issue=date(2024, 1, 1), maturity=date(2026, 1, 1), face=100)
    s = date(2024, 7, 1)
    expected_dirty = 5 / 1.04**0.5 + 105 / 1.04**1.5
    assert P.dirty_price(b, s, 0.04) == pytest.approx(expected_dirty, abs=1e-12)
    assert P.accrued_interest(b, s) == Decimal("2.5")
    assert P.clean_price(b, s, 0.04) == pytest.approx(expected_dirty - 2.5, abs=1e-12)


def test_accrued_30_360_semiannual():
    # Period 2024-01-15 -> 2024-07-15, settlement 2024-05-20.
    # 30/360 days = 30*(5-1) + (20-15) = 125. Accrued = 1000 * 0.0725 * 125/360 = 25.17361111...
    b = bond(rate="0.0725")
    got = P.accrued_interest(b, date(2024, 5, 20))
    assert abs(got - D34(1000) * D34("0.0725") * D34(125) / D34(360)) < Decimal("1e-30")


def test_accrued_act_act_icma_short_front_stub():
    # Issue 2024-03-01, first regular date 2024-07-15, notional period 2024-01-15 -> 2024-07-15 (182 days).
    # Settlement 2024-05-20: Mar 1 -> Apr 1 = 31, Apr 1 -> May 1 = 30, May 1 -> May 20 = 19 => 80 days.
    # Accrued = 1000 * 0.06 * 80 / (2 * 182) = 13.186813...
    b = bond("ACT/ACT ICMA", rate="0.06", issue=date(2024, 3, 1), maturity=date(2026, 1, 15))
    got = P.accrued_interest(b, date(2024, 5, 20))
    assert abs(got - D34(1000) * D34("0.06") * D34(80) / D34(364)) < Decimal("1e-30")


def test_icma_long_front_stub_coupon():
    # Long first period 2024-03-01 -> 2025-01-15 over notional periods
    #   2024-01-15 -> 2024-07-15 (182 days, of which 136 from Mar 1)
    #   2024-07-15 -> 2025-01-15 (184 days, all of it)
    # coupon = 1000 * 0.06 * (136/182 + 184/184) / 2
    b = bond("ACT/ACT ICMA", rate="0.06", issue=date(2024, 3, 1), maturity=date(2026, 1, 15), first_coupon=date(2025, 1, 15))
    first = P.cash_flows(b)[0]
    expected = 1000 * 0.06 * (136 / 182 + 1) / 2
    assert float(first.amount) == pytest.approx(expected, abs=1e-12)


def test_front_stub_notional_follows_roll_grid_not_month_end():
    # eom=True but the anchor 2004-02-28 is not a month end (2004 is a leap year),
    # so the roll grid is the 28th. The front stub 2001-02-01 -> 2001-02-28 sits in
    # notional period 2000-02-28 -> 2001-02-28 = 366 days (contains 2000-02-29).
    # Stub = 27 days. Coupon = 1000 * 0.0001 * 27 / 366 / 1 (annual).
    # QuantLib 1.44 uses 2000-02-29 -> 2001-02-28 (365 days) here instead; see qlref.
    b = FixedRateBond(
        "E", Decimal(1000), Decimal("0.0001"), 1, date(2001, 2, 1), date(2004, 2, 29),
        "ACT/ACT ICMA", eom=True, penultimate_coupon=date(2004, 2, 28),
    )
    first = b.schedule.periods[0]
    assert first.notional == (date(2000, 2, 28), date(2001, 2, 28))
    assert float(P.cash_flows(b)[0].amount) == pytest.approx(1000 * 0.0001 * 27 / 366, abs=1e-15)


def test_front_stub_after_capped_day_uses_grid_notional():
    # Zero coupon, ACT/360 (discounting in ACT notional periods), maturity 2000-08-30, semiannual.
    # Grid: 2000-08-30, 2000-02-29 (capped), then 1999-08-30 (from the anchor, day 30).
    # Stub 2000-02-05 -> 2000-02-29 = 24 days in notional 1999-08-30 -> 2000-02-29:
    #   1 + 30 + 31 + 30 + 31 + 31 + 29 = 183 days.
    # Regular period 2000-02-29 -> 2000-08-30 counts as 1.
    # dirty = 100 / 1.125^(1 + 24/183) at y = 25%.
    # (QuantLib 1.44 steps back from 2000-02-29 to 1999-08-29, i.e. 184 days; see qlref.)
    b = FixedRateBond("Z", Decimal(1000), Decimal(0), 2, date(2000, 2, 5), date(2000, 8, 30), "ACT/360", eom=False)
    assert b.schedule.periods[0].notional == (date(1999, 8, 30), date(2000, 2, 29))
    assert P.dirty_price(b, date(2000, 2, 5), 0.25) == pytest.approx(100 / 1.125 ** (1 + 24 / 183), abs=1e-12)


def test_act_360_coupon_depends_on_period_length():
    # ACT/360: coupon = face * rate * days/360.
    # 2024-01-15 -> 2024-07-15 = 182 days; 2024-07-15 -> 2025-01-15 = 184 days.
    b = bond("ACT/360", rate="0.0725")
    cfs = P.cash_flows(b)
    assert float(cfs[0].amount) == pytest.approx(1000 * 0.0725 * 182 / 360, abs=1e-12)
    assert float(cfs[1].amount) == pytest.approx(1000 * 0.0725 * 184 / 360, abs=1e-12)


def test_redemption_cash_flow_and_payment_dates():
    # Maturity 2029-01-15 is a Monday; 2028-07-15 is a Saturday -> paid Mon 2028-07-17 (Following).
    b = bond()
    cfs = P.cash_flows(b)
    assert cfs[-1].kind == "redemption" and cfs[-1].amount == Decimal(1000)
    assert cfs[-1].payment_date == date(2029, 1, 15)
    assert [c for c in cfs if c.accrual_end == date(2028, 7, 15)][0].payment_date == date(2028, 7, 17)


# ---------------------------------------------------------------- QuantLib cross-checks

DCS = ["ACT/360", "ACT/365F", "30/360 US", "30/360 BB", "ACT/ACT ICMA"]


@st.composite
def bonds(draw, dcs=DCS):
    dc = draw(st.sampled_from(dcs))
    freq = draw(st.sampled_from([1, 2, 4, 12]))
    months = 12 // freq
    issue = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)))
    n_periods = draw(st.integers(1, 60 if freq == 12 else 40))
    eom = True if dc == "30/360 US" else draw(st.booleans())
    use_month_end = draw(st.booleans())
    maturity = add_months(issue, n_periods * months, use_month_end)
    maturity += timedelta(days=draw(st.integers(0, 25)))  # often off-grid -> front stub
    assume(maturity > issue + timedelta(days=5))
    pen = None
    if draw(st.booleans()) and n_periods > 2:
        pen = maturity - timedelta(days=draw(st.integers(1, 28 * months)))
        assume(pen > issue + timedelta(days=1))
    rate = draw(st.decimals(min_value=Decimal("0"), max_value=Decimal("0.15"), places=4))
    redemption = draw(st.sampled_from([Decimal(100), Decimal(100), Decimal("102.5")]))
    return FixedRateBond("H", Decimal(1000), rate, freq, issue, maturity, dc, eom=eom, penultimate_coupon=pen, redemption=redemption)


@st.composite
def bond_and_settlement(draw, dcs=DCS):
    b = draw(bonds(dcs))
    days = (b.maturity_date - b.issue_date).days
    s = b.issue_date + timedelta(days=draw(st.integers(0, days - 1)))
    return b, s


@settings(max_examples=300, deadline=None)
@given(bond_and_settlement(), st.floats(-0.02, 0.25))
def test_dirty_price_and_accrued_match_quantlib(bs, y):
    b, s = bs
    assume(not stub_reference_differs(b))  # see qlref; covered by hand-computed tests
    q = QLBond(b)
    assert P.dirty_price(b, s, y) == pytest.approx(q.dirty_price(s, y), rel=1e-11, abs=1e-10)
    assert float(P.accrued_interest(b, s)) / 10 == pytest.approx(q.accrued_per_100(s), abs=1e-10)


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(), st.floats(0.0, 0.2))
def test_yield_matches_quantlib(bs, y):
    b, s = bs
    assume(not stub_reference_differs(b))
    q = QLBond(b)
    clean = q.clean_price(s, y)
    assume(clean > 1.0)
    ours = P.yield_to_maturity(b, s, clean)
    assert ours == pytest.approx(q.ytm(s, clean), abs=1e-9)
    assert ours == pytest.approx(y, abs=1e-9)


# ---------------------------------------------------------------- invariants


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(), st.floats(-0.05, 0.5), st.floats(1e-4, 0.3))
def test_price_strictly_decreasing_in_yield(bs, y, dy):
    b, s = bs
    f = P.prepare(b, s)
    # Holds whenever some cash flow is still in the future (t > 0); the t = 0 case
    # is a 30/360 edge covered by test_zero_remaining_time_30_360 below.
    assume(max(f.times) > 0)
    assert f.dirty_price(y + dy) < f.dirty_price(y)


def test_zero_remaining_time_30_360():
    # 30/360 US: 30 Oct -> 31 Oct is 0 days (D2 = 31 with D1 = 30 becomes 30).
    # Last period 31 Jul -> 31 Oct, settlement 30 Oct: accrued = 90/360 of 6% on 1000
    # = 15.00, the full coupon, and the final cash flow has discount time 0.
    # The price is then the same at every yield, so a yield cannot be implied.
    b = bond("30/360 US", rate="0.06", freq=4, issue=date(2001, 1, 31), maturity=date(2001, 10, 31))
    s = date(2001, 10, 30)
    assert P.accrued_interest(b, s) == Decimal("15")
    f = P.prepare(b, s)
    assert f.times == (0.0,)
    assert f.dirty_price(0.01) == f.dirty_price(0.20) == pytest.approx(101.5, abs=1e-12)
    with pytest.raises(P.YieldSolveError, match="yield is undefined"):
        P.yield_to_maturity(b, s, 100.0)


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(), st.floats(-0.02, 0.3))
def test_yield_price_round_trip(bs, y):
    b, s = bs
    clean = P.clean_price(b, s, y)
    y2 = P.yield_to_maturity(b, s, clean)
    assert y2 == pytest.approx(y, abs=1e-9)
    # The solver stops within DEFAULT_TOL in yield, so the repriced value may move by
    # up to |dP/dy| * DEFAULT_TOL (about 7.6e-9 for a 39-year bond priced near 379).
    # Allow twice that, plus 1e-10 for rounding.
    from bondpricer.risk import risk_measures

    dollar_duration = risk_measures(b, s, y).modified_duration * P.dirty_price(b, s, y)
    tol = 2 * dollar_duration * P.DEFAULT_TOL + 1e-10
    assert P.clean_price(b, s, y2) == pytest.approx(clean, abs=tol)


@settings(max_examples=200, deadline=None)
@given(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)),
    st.sampled_from([1, 2, 4, 12]),
    st.integers(1, 40),
    st.decimals(min_value=Decimal("0.001"), max_value=Decimal("0.15"), places=4),
    st.booleans(),
)
def test_price_at_par_yield_is_par_at_issue_icma(issue, freq, n, rate, eom):
    # Regular ACT/ACT ICMA schedule: each coupon is exactly rate/f and every
    # period counts as 1, so at y = coupon rate the price is 100 per 100 face.
    maturity = add_months(issue, n * (12 // freq))
    b = FixedRateBond("P", Decimal(1000), rate, freq, issue, maturity, "ACT/ACT ICMA", eom=eom)
    assume(not any(p.is_stub for p in b.schedule.periods))
    assert P.dirty_price(b, issue, float(rate)) == pytest.approx(100.0, abs=1e-10)


@pytest.mark.parametrize("dc", ["30/360 US", "30/360 BB"])
@pytest.mark.parametrize("freq", [1, 2, 4, 12])
def test_price_at_par_yield_is_par_at_issue_30_360(dc, freq):
    # Roll day 15 (<= 28): every 30/360 period is exactly 360/f days, so coupon = rate/f.
    issue = date(2024, 1, 15)
    b = FixedRateBond("P", Decimal(500), Decimal("0.0675"), freq, issue, date(2034, 1, 15), dc)
    assert P.dirty_price(b, issue, 0.0675) == pytest.approx(100.0, abs=1e-10)


def test_par_invariant_does_not_hold_for_act_360():
    # Documented limit: ACT/360 coupons are rate*days/360, which over a year is
    # rate*365/360 > rate, so at y = coupon the price is above par.
    b = bond("ACT/360", rate="0.06")
    assert P.dirty_price(b, b.issue_date, 0.06) > 100.0


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(dcs=["ACT/360", "ACT/365F", "ACT/ACT ICMA"]))
def test_accrued_zero_on_coupon_date_and_linear_in_act(bs):
    b, s = bs
    # Zero on every coupon (period start) date.
    for p in b.schedule.periods:
        assert P.accrued_interest(b, p.accrual_start) == 0
    # Linear within a period: equal daily increments for regular periods
    # (and within one notional sub-period of a stub).
    p = next(p for p in b.schedule.periods if p.accrual_start <= s < p.accrual_end)
    n = p.notional
    seg = next((a, c) for a, c in zip(n, n[1:]) if a <= s < c) if p.is_stub else (p.accrual_start, p.accrual_end)
    lo = max(seg[0], p.accrual_start)
    hi = min(seg[1], p.accrual_end)
    assume((hi - lo).days >= 3)
    a0 = P.accrued_interest(b, lo)
    a1 = P.accrued_interest(b, lo + timedelta(days=1))
    for k in (2, (hi - lo).days - 1):
        ak = P.accrued_interest(b, lo + timedelta(days=k))
        assert ak - a0 == pytest.approx(k * (a1 - a0), abs=Decimal("1e-25"))


@settings(max_examples=200, deadline=None)
@given(bonds(dcs=["ACT/360", "ACT/365F"]))
def test_total_coupons_act_fixed_denominator(b):
    # Actual days telescope over the schedule: total coupons = face*rate*(maturity-issue)/D.
    # Each coupon is rounded once per operation at 34 significant digits, so allow
    # a few units in the 30th decimal place per coupon (amounts are below 10^4).
    denom = 360 if b.day_count.value == "ACT/360" else 365
    coupons = [c.amount for c in P.cash_flows(b) if c.kind == "coupon"]
    with localcontext(Context(prec=50)):
        total = sum(coupons)
        expected = b.face_value * b.coupon_rate * (b.maturity_date - b.issue_date).days / Decimal(denom)
    assert abs(total - expected) <= len(coupons) * Decimal("1e-29")


@settings(max_examples=200, deadline=None)
@given(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)),
    st.sampled_from([1, 2, 4, 12]),
    st.integers(1, 40),
)
def test_total_coupons_icma_regular(issue, freq, n):
    # Regular ICMA schedule: n coupons of face*rate/f each.
    b = FixedRateBond("C", Decimal(1000), Decimal("0.0725"), freq, issue, add_months(issue, n * (12 // freq)), "ACT/ACT ICMA", eom=False)
    assume(not any(p.is_stub for p in b.schedule.periods))
    total = sum(c.amount for c in P.cash_flows(b) if c.kind == "coupon")
    assert total == pytest.approx(Decimal(1000) * Decimal("0.0725") * len(b.schedule.periods) / freq, abs=Decimal("1e-24"))


@pytest.mark.parametrize("dc", ["30/360 US", "30/360 BB"])
def test_total_coupons_30_360_roll_day_15(dc):
    # 10 years semiannual on the 15th: 20 coupons of 1000*0.0725/2 = 36.25, total 725.
    b = FixedRateBond("C", Decimal(1000), Decimal("0.0725"), 2, date(2024, 1, 15), date(2034, 1, 15), dc)
    assert sum(c.amount for c in P.cash_flows(b) if c.kind == "coupon") == Decimal("725")


def test_results_do_not_depend_on_global_decimal_context():
    b = bond("ACT/360", rate="0.0725", issue=date(2024, 3, 1), maturity=date(2034, 9, 30))
    s = date(2026, 10, 7)
    base = (P.cash_flows(b), P.accrued_interest(b, s), P.dirty_price(b, s, 0.0681))
    with localcontext(Context(prec=6)):
        assert (P.cash_flows(b), P.accrued_interest(b, s), P.dirty_price(b, s, 0.0681)) == base


def test_pricing_is_deterministic():
    b = bond("ACT/ACT ICMA", rate="0.0725", issue=date(2024, 3, 1), maturity=date(2034, 9, 30))
    s = date(2026, 10, 7)
    first = (P.dirty_price(b, s, 0.0681), P.accrued_interest(b, s), P.yield_to_maturity(b, s, 101.25))
    second = (P.dirty_price(b, s, 0.0681), P.accrued_interest(b, s), P.yield_to_maturity(b, s, 101.25))
    assert first == second


# ---------------------------------------------------------------- failures


def test_settlement_before_issue_raises():
    with pytest.raises(P.PricingError, match="before issue"):
        P.dirty_price(bond(), date(2023, 12, 31), 0.05)


@pytest.mark.parametrize("s", [date(2029, 1, 15), date(2030, 1, 1)])
def test_settlement_on_or_after_maturity_raises(s):
    with pytest.raises(P.PricingError, match="on or after maturity"):
        P.accrued_interest(bond(), s)


def test_yield_below_minus_frequency_raises():
    with pytest.raises(P.PricingError, match="must be positive"):
        P.dirty_price(bond(freq=2), date(2024, 5, 1), -2.5)


@pytest.mark.parametrize("clean", [0.0, -5.0, float("nan"), float("inf")])
def test_non_positive_or_non_finite_price_raises(clean):
    with pytest.raises(P.YieldSolveError):
        P.yield_to_maturity(bond(), date(2024, 5, 1), clean)


def test_iteration_limit_raises():
    with pytest.raises(P.YieldSolveError, match="did not converge"):
        P.yield_to_maturity(bond(), date(2024, 5, 1), 97.0, max_iter=2)


def test_brent_requires_bracket():
    with pytest.raises(P.YieldSolveError, match="not bracketed"):
        P.brent(lambda x: x * x + 1.0, -1.0, 1.0)


def test_brent_finds_known_root():
    # x^3 - 2x - 5 = 0 (the textbook example Newton used) has the real root
    # 2.09455148154232659148...
    assert P.brent(lambda x: x**3 - 2 * x - 5, 2.0, 3.0, tol=1e-15) == pytest.approx(2.0945514815423265, abs=1e-14)

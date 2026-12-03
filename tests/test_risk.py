"""Risk measures: QuantLib cross-checks, finite-difference checks and hand values.

Finite-difference tolerances (central differences on the dirty price):
  modified duration, step h = 1e-5:  relative 1e-6
  convexity,         step h = 1e-4:  relative 1e-4
  DV01 vs (P(y-1bp) - P(y+1bp)) / 2: relative 2 * bp^2 * (T + 1)^2 / 6
The central-difference truncation error relative to the first derivative is
about h^2 * (T + 1)^2 / 6 for a last cash flow T years away (the third
derivative brings (t+1)(t+2)/f^2 <= (T+1)^2). For h = 1e-5 and T <= 41 that is
under 3e-8; for DV01 the step is fixed at 1bp, so its bound depends on T and
reaches ~3e-6 at 40 years. Rounding error is far smaller at these steps.
"""

import math
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondpricer import pricing as P
from bondpricer.instrument import FixedRateBond
from bondpricer.risk import BP, risk_from_flows, risk_measures
from qlref import QLBond, stub_reference_differs
from test_pricing import bond_and_settlement


def test_zero_coupon_hand_values():
    # Zero coupon, annual compounding, 30/360, issue 2024-01-01, maturity 2029-01-01, y = 5%,
    # settlement at issue: one cash flow of 100 at t = 5 years.
    #   P = 100 / 1.05^5 = 78.35261664684589...
    #   Macaulay = 5, Modified = 5 / 1.05, Convexity = 5*6 / 1.05^2,
    #   DV01 = Modified * P * 0.0001
    b = FixedRateBond("Z", Decimal(100), Decimal(0), 1, date(2024, 1, 1), date(2029, 1, 1), "30/360 US")
    r = risk_measures(b, date(2024, 1, 1), 0.05)
    assert r.dirty_price == pytest.approx(100 / 1.05**5, rel=1e-14)
    assert r.macaulay_duration == pytest.approx(5.0, rel=1e-14)
    assert r.modified_duration == pytest.approx(5 / 1.05, rel=1e-14)
    assert r.convexity == pytest.approx(30 / 1.05**2, rel=1e-14)
    assert r.dv01 == pytest.approx(5 / 1.05 * 100 / 1.05**5 * 1e-4, rel=1e-14)


def test_two_period_coupon_bond_hand_values():
    # 10% annual, 30/360, 2 years, y = 10% at issue -> price 100 (par).
    #   Macaulay = (1 * 10/1.1 + 2 * 110/1.21) / 100 = (9.0909... + 181.8181...) / 100 = 1.909090...
    #   Convexity = (1*2*10/1.1^3 + 2*3*110/1.1^4) / 100
    b = FixedRateBond("C", Decimal(100), Decimal("0.10"), 1, date(2024, 1, 1), date(2026, 1, 1), "30/360 BB")
    r = risk_measures(b, date(2024, 1, 1), 0.10)
    assert r.dirty_price == pytest.approx(100.0, abs=1e-12)
    assert r.macaulay_duration == pytest.approx((10 / 1.1 + 2 * 110 / 1.21) / 100, rel=1e-14)
    assert r.modified_duration == pytest.approx((10 / 1.1 + 2 * 110 / 1.21) / 100 / 1.1, rel=1e-14)
    assert r.convexity == pytest.approx((2 * 10 / 1.1**3 + 6 * 110 / 1.1**4) / 100, rel=1e-14)


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(), st.floats(0.0, 0.2))
def test_matches_quantlib(bs, y):
    b, s = bs
    assume(not stub_reference_differs(b))
    q = QLBond(b)
    r = risk_measures(b, s, y)
    assert r.macaulay_duration == pytest.approx(q.macaulay(s, y), rel=1e-10)
    assert r.modified_duration == pytest.approx(q.modified(s, y), rel=1e-10)
    assert r.convexity == pytest.approx(q.convexity(s, y), rel=1e-10)
    # QuantLib's basisPointValue is the 2nd-order Taylor change for +1bp on the
    # bond's notional: -(D*P*bp - 0.5*C*P*bp^2) * face/100.
    face = float(b.face_value)
    expected_bpv = -(r.dv01 - 0.5 * r.convexity * r.dirty_price * BP * BP) * face / 100
    assert q.bpv(s, y) == pytest.approx(expected_bpv, rel=1e-9, abs=1e-12)


@settings(max_examples=300, deadline=None)
@given(bond_and_settlement(), st.floats(-0.02, 0.3))
def test_match_finite_differences(bs, y):
    b, s = bs
    flows = P.prepare(b, s)
    r = risk_from_flows(flows, y)
    p0 = flows.dirty_price(y)

    h = 1e-5
    fd_mod = (flows.dirty_price(y - h) - flows.dirty_price(y + h)) / (2 * h * p0)
    assert r.modified_duration == pytest.approx(fd_mod, rel=1e-6, abs=1e-9)
    assert r.macaulay_duration == pytest.approx(fd_mod * (1 + y / b.frequency), rel=1e-6, abs=1e-9)

    h = 1e-4
    fd_conv = (flows.dirty_price(y + h) - 2 * p0 + flows.dirty_price(y - h)) / (h * h * p0)
    assert r.convexity == pytest.approx(fd_conv, rel=1e-4, abs=1e-6)

    fd_dv01 = (flows.dirty_price(y - BP) - flows.dirty_price(y + BP)) / 2
    years = flows.times[-1] / b.frequency
    assert r.dv01 == pytest.approx(fd_dv01, rel=2 * BP**2 * (years + 1) ** 2 / 6, abs=1e-12)


@settings(max_examples=200, deadline=None)
@given(bond_and_settlement(), st.floats(0.0, 0.3))
def test_basic_bounds(bs, y):
    # Positive cash flows: 0 < Macaulay <= time to the last cash flow in years,
    # modified < Macaulay for y > 0, convexity > 0.
    b, s = bs
    flows = P.prepare(b, s)
    assume(max(flows.times) > 0)  # all-zero times: see test_zero_remaining_time_30_360
    r = risk_from_flows(flows, y)
    assert 0 < r.macaulay_duration <= flows.times[-1] / b.frequency + 1e-12
    if y > 1e-9:  # below this 1 + y/f rounds to 1.0 in double precision
        assert r.modified_duration < r.macaulay_duration
    assert r.convexity > 0 and r.dv01 > 0


def test_risk_rejects_bad_yield():
    b = FixedRateBond("C", Decimal(100), Decimal("0.05"), 2, date(2024, 1, 1), date(2026, 1, 1), "30/360 US")
    with pytest.raises(P.PricingError):
        risk_measures(b, date(2024, 1, 1), -3.0)
    with pytest.raises(P.PricingError):
        risk_measures(b, date(2024, 1, 1), math.nan)

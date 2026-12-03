from datetime import date
from decimal import Decimal

import pytest

from bondpricer.daycount import DayCount
from bondpricer.instrument import FixedRateBond, TermSheetError


def make(**over):
    kw = dict(
        identifier="T1",
        face_value=Decimal(1000),
        coupon_rate=Decimal("0.05"),
        frequency=2,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2029, 1, 15),
        day_count="30/360 US",
    )
    kw.update(over)
    return FixedRateBond(**kw)


def test_valid_bond_builds_schedule():
    b = make()
    assert b.day_count is DayCount.THIRTY_360_US
    assert len(b.schedule.periods) == 10  # 5 years semiannual
    assert b.redemption_amount == Decimal(1000)


def test_float_inputs_are_taken_at_face_value():
    # 0.05 as a float is 0.05000000000000000277...; we want exactly 0.05.
    assert make(coupon_rate=0.05).coupon_rate == Decimal("0.05")


def test_redemption_above_par():
    # 1000 * 102 / 100 = 1020
    assert make(redemption=Decimal(102)).redemption_amount == Decimal(1020)


@pytest.mark.parametrize(
    "over, msg",
    [
        (dict(face_value=0), "face_value must be positive"),
        (dict(face_value=-100), "face_value must be positive"),
        (dict(face_value="abc"), "face_value is not a number"),
        (dict(face_value=float("nan")), "face_value must be finite"),
        (dict(coupon_rate=Decimal("-0.01")), "coupon_rate must not be negative"),
        (dict(redemption=0), "redemption must be positive"),
        (dict(frequency=3), "frequency must be one of"),
        (dict(frequency=True), "frequency must be one of"),
        (dict(maturity_date=date(2024, 1, 15)), "must be after issue_date"),
        (dict(maturity_date=date(2020, 1, 15)), "must be after issue_date"),
        (dict(issue_date="2024-01-15"), "must be a date"),
        (dict(day_count="ACT/ACT ISDA"), "unknown day count"),
        (dict(business_day_convention="Nearest"), "unknown business-day convention"),
        (dict(first_coupon=date(2024, 5, 3)), "not on the coupon grid"),
    ],
)
def test_invalid_term_sheet_raises(over, msg):
    with pytest.raises(TermSheetError, match=msg):
        make(**over)


def test_zero_coupon_rate_is_allowed():
    assert make(coupon_rate=0).coupon_rate == 0

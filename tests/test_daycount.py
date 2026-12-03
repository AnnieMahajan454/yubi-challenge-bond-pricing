"""Day-count tests.

Expected values are worked out by hand (arithmetic in the comments) or taken
from QuantLib 1.44, which is an independent implementation.
"""

from datetime import date, timedelta
from decimal import Context, Decimal

import pytest
import QuantLib as ql
from hypothesis import given, settings
from hypothesis import strategies as st

from bondpricer.daycount import (
    DayCount,
    act_360,
    act_365_fixed,
    act_act_icma,
    actual_days,
    day_count_days,
    thirty_360_bond_basis,
    thirty_360_bond_basis_days,
    thirty_360_us,
    thirty_360_us_days,
)


def frac(num: int, den: int) -> Decimal:
    """Exact ratio rounded to 34 significant digits, the library's documented precision."""
    return Context(prec=34).divide(Decimal(num), Decimal(den))


def qd(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


# ---------------------------------------------------------------- ACT/360, ACT/365F


def test_act_conventions_over_leap_year():
    # 2024 is a leap year: 2024-01-01 -> 2025-01-01 is 366 actual days.
    assert actual_days(date(2024, 1, 1), date(2025, 1, 1)) == 366
    assert act_365_fixed(date(2024, 1, 1), date(2025, 1, 1)) == frac(366, 365)
    assert act_360(date(2024, 1, 1), date(2025, 1, 1)) == frac(366, 360)


def test_act_conventions_over_non_leap_year():
    # 2023-01-01 -> 2024-01-01: 365 days, so ACT/365F is exactly 1.
    assert act_365_fixed(date(2023, 1, 1), date(2024, 1, 1)) == Decimal(1)
    # 365 / 360 = 1.013888...
    assert act_360(date(2023, 1, 1), date(2024, 1, 1)) == frac(365, 360)


def test_act_across_end_of_february_leap_and_non_leap():
    # 2024-02-28 -> 2024-03-01 crosses 29 Feb: 2 days. Same span in 2023: 1 day.
    assert actual_days(date(2024, 2, 28), date(2024, 3, 1)) == 2
    assert actual_days(date(2023, 2, 28), date(2023, 3, 1)) == 1


def test_zero_length_period_is_zero():
    d = date(2024, 5, 15)
    for f in (act_360, act_365_fixed, thirty_360_us, thirty_360_bond_basis):
        assert f(d, d) == 0


# ---------------------------------------------------------------- 30/360 US (SIFMA)
#
# days = 360*(Y2-Y1) + 30*(M2-M1) + (D2-D1) after the adjustments below.


def test_us_end_feb_leap_to_31st():
    # D1 = 29 Feb 2024 is last of Feb -> D1 = 30. D2 = 31 and D1 >= 30 -> D2 = 30.
    # 30*(3-2) + (30-30) = 30
    assert thirty_360_us_days(date(2024, 2, 29), date(2024, 3, 31)) == 30


def test_us_end_feb_non_eom_bond_skips_february_rule():
    # eom=False: D1 stays 29; D2 = 31 but D1 < 30 so D2 stays 31.
    # 30*1 + (31-29) = 32
    assert thirty_360_us_days(date(2024, 2, 29), date(2024, 3, 31), eom=False) == 32


def test_us_end_feb_non_leap_to_31_aug():
    # D1 = 28 Feb 2023 is last of Feb -> 30; D2 = 31 -> 30. 30*6 + 0 = 180
    assert thirty_360_us_days(date(2023, 2, 28), date(2023, 8, 31)) == 180


def test_us_28_feb_in_leap_year_is_not_end_of_month():
    # 28 Feb 2024 is not last of Feb, so no rule fires: 29 - 28 = 1
    assert thirty_360_us_days(date(2024, 2, 28), date(2024, 2, 29)) == 1


def test_us_both_end_feb():
    # Both last of Feb: D2 = 30, D1 = 30. 360*1 + 0 + 0 = 360
    assert thirty_360_us_days(date(2023, 2, 28), date(2024, 2, 29)) == 360


def test_us_31st_to_31st():
    # D1 = 31 -> 30; D2 = 31 with D1 >= 30 -> 30. 30*2 = 60
    assert thirty_360_us_days(date(2024, 1, 31), date(2024, 3, 31)) == 60


def test_us_d2_31_kept_when_d1_below_30():
    # D1 = 15, D2 = 31 kept. 30*2 + 16 = 76
    assert thirty_360_us_days(date(2024, 1, 15), date(2024, 3, 31)) == 76


def test_us_half_year_is_exactly_half():
    # Coupon periods on the 15th are 180 days -> 0.5
    assert thirty_360_us(date(2024, 1, 15), date(2024, 7, 15)) == Decimal("0.5")


# ---------------------------------------------------------------- 30/360 Bond Basis


def test_bb_end_feb_has_no_february_rule():
    # D1 = 28 stays; D2 = 31 kept since D1 != 30. 30*6 + 3 = 183
    assert thirty_360_bond_basis_days(date(2023, 2, 28), date(2023, 8, 31)) == 183
    # D1 = 29 stays; D2 = 31 kept. 30 + 2 = 32
    assert thirty_360_bond_basis_days(date(2024, 2, 29), date(2024, 3, 31)) == 32


def test_bb_30th_to_31st():
    # D1 = 30, D2 = 31 -> 30. 30*2 = 60
    assert thirty_360_bond_basis_days(date(2024, 1, 30), date(2024, 3, 31)) == 60


def test_bb_31st_to_31st():
    # D1 = 31 -> 30, then D2 = 31 -> 30. 60
    assert thirty_360_bond_basis_days(date(2024, 1, 31), date(2024, 3, 31)) == 60


def test_bb_into_february_end():
    # 31 Jan -> 28 Feb 2023: D1 -> 30, D2 = 28. 30*1 + (28-30) = 28
    assert thirty_360_bond_basis_days(date(2023, 1, 31), date(2023, 2, 28)) == 28


# ---------------------------------------------------------------- ACT/ACT ICMA


def test_icma_partial_period():
    # Period 15 Jan 2024 -> 15 Jul 2024: 16 (rest of Jan) + 29 + 31 + 30 + 31 + 30 + 15 = 182
    # Accrual 15 Jan -> 15 Mar: 16 + 29 + 15 = 60.  fraction = 60 / (2 * 182)
    got = act_act_icma(date(2024, 1, 15), date(2024, 3, 15), date(2024, 1, 15), date(2024, 7, 15), 2)
    assert got == frac(60, 364)


def test_icma_full_period_is_one_over_frequency():
    for freq, months in ((1, 12), (2, 6), (4, 3), (12, 1)):
        start = date(2024, 1, 31) if months != 12 else date(2023, 6, 30)
        end = _add_months(start, months)
        assert act_act_icma(start, end, start, end, freq) == frac(1, freq)


def test_icma_rejects_span_outside_reference_period():
    with pytest.raises(ValueError):
        act_act_icma(date(2024, 1, 1), date(2024, 8, 1), date(2024, 1, 15), date(2024, 7, 15), 2)


def test_icma_rejects_bad_frequency():
    with pytest.raises(ValueError):
        act_act_icma(date(2024, 1, 15), date(2024, 2, 15), date(2024, 1, 15), date(2024, 7, 15), 0)


def test_end_before_start_raises():
    for f in (act_360, act_365_fixed, thirty_360_us, thirty_360_bond_basis):
        with pytest.raises(ValueError):
            f(date(2024, 3, 1), date(2024, 2, 1))


def test_day_count_days_dispatch():
    a, b = date(2023, 2, 28), date(2023, 8, 31)
    assert day_count_days(DayCount.THIRTY_360_US, a, b) == 180
    assert day_count_days(DayCount.THIRTY_360_BB, a, b) == 183
    assert day_count_days(DayCount.ACT_360, a, b) == 184
    assert day_count_days("ACT/ACT ICMA", a, b) == 184


def _add_months(d: date, n: int) -> date:
    import calendar

    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


# ---------------------------------------------------------------- QuantLib cross-checks

dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2070, 12, 31))
# Bias towards month ends and February, where the rules differ.
month_ends = st.builds(
    lambda y, m: _add_months(date(y, m, 1), 1) - timedelta(days=1),
    st.integers(1990, 2070),
    st.integers(1, 12),
)
any_date = st.one_of(dates, month_ends)


@settings(max_examples=500, deadline=None)
@given(any_date, any_date)
def test_matches_quantlib(a, b):
    a, b = min(a, b), max(a, b)
    assert actual_days(a, b) == ql.Actual360().dayCount(qd(a), qd(b))
    assert float(act_360(a, b)) == pytest.approx(ql.Actual360().yearFraction(qd(a), qd(b)), abs=1e-15)
    assert float(act_365_fixed(a, b)) == pytest.approx(
        ql.Actual365Fixed().yearFraction(qd(a), qd(b)), abs=1e-15
    )
    # QuantLib's USA variant always applies the February rules, i.e. eom=True.
    assert thirty_360_us_days(a, b, eom=True) == ql.Thirty360(ql.Thirty360.USA).dayCount(qd(a), qd(b))
    assert thirty_360_bond_basis_days(a, b) == ql.Thirty360(ql.Thirty360.BondBasis).dayCount(
        qd(a), qd(b)
    )


@settings(max_examples=300, deadline=None)
@given(
    any_date,
    st.sampled_from([(1, 12), (2, 6), (4, 3), (12, 1)]),
    st.floats(0, 1),
)
def test_icma_matches_quantlib(ref_start, freq_months, frac):
    freq, months = freq_months
    ref_end = _add_months(ref_start, months)
    span = (ref_end - ref_start).days
    end = ref_start + timedelta(days=int(frac * span))
    expected = ql.ActualActual(ql.ActualActual.ISMA).yearFraction(
        qd(ref_start), qd(end), qd(ref_start), qd(ref_end)
    )
    assert float(act_act_icma(ref_start, end, ref_start, ref_end, freq)) == pytest.approx(expected, abs=1e-15)

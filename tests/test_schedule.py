"""Schedule tests.

Hand-built expected schedules are listed date by date in each test. Weekdays
were checked with datetime.strftime('%a'): 2024-06-15 Sat, 2024-12-15 Sun,
2025-06-15 Sun, 2025-12-15 Mon.
"""

from datetime import date, timedelta

import pytest
import QuantLib as ql
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from bondpricer.calendars import BusinessDayConvention as BDC
from bondpricer.calendars import HolidayCalendar
from bondpricer.schedule import add_months, generate_schedule

WEEKENDS = HolidayCalendar()


def gen(issue, maturity, freq=2, eom=True, cal=WEEKENDS, bdc=BDC.UNADJUSTED, **kw):
    return generate_schedule(issue, maturity, freq, cal, bdc, eom, **kw)


def test_regular_semiannual_no_stub():
    s = gen(date(2024, 1, 15), date(2027, 1, 15))
    assert s.accrual_dates() == [
        date(2024, 1, 15), date(2024, 7, 15), date(2025, 1, 15),
        date(2025, 7, 15), date(2026, 1, 15), date(2026, 7, 15), date(2027, 1, 15),
    ]
    assert not any(p.is_stub for p in s.periods)
    assert all(p.notional == (p.accrual_start, p.accrual_end) for p in s.periods)


def test_short_front_stub():
    # Rolling back from 2026-01-15 by 6 months: 2025-07-15, 2025-01-15, 2024-07-15,
    # then 2024-01-15 which is before the 2024-03-01 issue, so the first period is
    # a short stub 2024-03-01 -> 2024-07-15 inside notional period 2024-01-15 -> 2024-07-15.
    s = gen(date(2024, 3, 1), date(2026, 1, 15))
    assert s.accrual_dates() == [
        date(2024, 3, 1), date(2024, 7, 15), date(2025, 1, 15), date(2025, 7, 15), date(2026, 1, 15),
    ]
    first = s.periods[0]
    assert first.is_stub
    assert first.notional == (date(2024, 1, 15), date(2024, 7, 15))
    assert not any(p.is_stub for p in s.periods[1:])


def test_long_front_stub_with_first_coupon():
    # First coupon 2025-01-15 skips the 2024-07-15 grid date: one long period
    # 2024-03-01 -> 2025-01-15 covering notional periods 2024-01-15 -> 2024-07-15 -> 2025-01-15.
    s = gen(date(2024, 3, 1), date(2026, 1, 15), first_coupon=date(2025, 1, 15))
    assert s.accrual_dates() == [date(2024, 3, 1), date(2025, 1, 15), date(2025, 7, 15), date(2026, 1, 15)]
    assert s.periods[0].is_stub
    assert s.periods[0].notional == (date(2024, 1, 15), date(2024, 7, 15), date(2025, 1, 15))


def test_first_coupon_off_grid_raises():
    with pytest.raises(ValueError, match="not on the coupon grid"):
        gen(date(2024, 3, 1), date(2026, 1, 15), first_coupon=date(2025, 1, 20))


def test_short_back_stub_with_penultimate():
    # Grid rolled from 2025-07-15: 2025-01-15, 2024-07-15, 2024-01-15 (= issue).
    # Last period 2025-07-15 -> 2025-09-30 is a short back stub, notional 2025-07-15 -> 2026-01-15.
    s = gen(date(2024, 1, 15), date(2025, 9, 30), penultimate_coupon=date(2025, 7, 15))
    assert s.accrual_dates() == [
        date(2024, 1, 15), date(2024, 7, 15), date(2025, 1, 15), date(2025, 7, 15), date(2025, 9, 30),
    ]
    assert s.periods[-1].is_stub
    assert s.periods[-1].notional == (date(2025, 7, 15), date(2026, 1, 15))
    assert not any(p.is_stub for p in s.periods[:-1])


def test_long_back_stub():
    # 2025-01-15 -> 2025-09-30 spans notional 2025-01-15 -> 2025-07-15 -> 2026-01-15.
    s = gen(date(2024, 1, 15), date(2025, 9, 30), penultimate_coupon=date(2025, 1, 15))
    assert s.periods[-1].notional == (date(2025, 1, 15), date(2025, 7, 15), date(2026, 1, 15))
    assert s.periods[-1].is_stub


def test_stubs_at_both_ends():
    s = gen(
        date(2024, 3, 1), date(2025, 9, 30),
        first_coupon=date(2024, 7, 15), penultimate_coupon=date(2025, 7, 15),
    )
    assert s.accrual_dates() == [
        date(2024, 3, 1), date(2024, 7, 15), date(2025, 1, 15), date(2025, 7, 15), date(2025, 9, 30),
    ]
    assert s.periods[0].is_stub and s.periods[-1].is_stub


def test_end_of_month_rule_on():
    # Maturity 28 Feb 2025 is a month end, so with eom every date is a month end,
    # including 29 Feb 2024 (leap year) and 31 Aug.
    s = gen(date(2023, 8, 31), date(2025, 2, 28), eom=True)
    assert s.accrual_dates() == [date(2023, 8, 31), date(2024, 2, 29), date(2024, 8, 31), date(2025, 2, 28)]


def test_end_of_month_rule_off():
    # Without eom the day 28 is kept: 2024-08-28, 2024-02-28, 2023-08-28 (< issue).
    # So 2023-08-31 -> 2024-02-28 is a short front stub.
    s = gen(date(2023, 8, 31), date(2025, 2, 28), eom=False)
    assert s.accrual_dates() == [date(2023, 8, 31), date(2024, 2, 28), date(2024, 8, 28), date(2025, 2, 28)]
    assert s.periods[0].is_stub


def test_end_of_month_30_june():
    # 30 Jun is a month end: eom gives 31 Dec, otherwise 30 Dec.
    on = gen(date(2023, 6, 30), date(2025, 6, 30), eom=True).accrual_dates()
    off = gen(date(2023, 6, 30), date(2025, 6, 30), eom=False).accrual_dates()
    assert date(2024, 12, 31) in on and date(2023, 12, 31) in on
    assert date(2024, 12, 30) in off and date(2023, 12, 30) in off


def test_day_31_does_not_drift_after_short_month():
    # Not a month-end anchor problem: maturity 31 Jan, quarterly, eom off.
    # Each date is computed from the anchor, so after 30 Apr we get 31 Jan again, not 30 Jan.
    s = gen(date(2024, 1, 31), date(2025, 1, 31), freq=4, eom=False)
    assert s.accrual_dates() == [
        date(2024, 1, 31), date(2024, 4, 30), date(2024, 7, 31), date(2024, 10, 31), date(2025, 1, 31),
    ]


def test_first_period_notional_does_not_drift():
    # Maturity 31 Mar, semiannual, eom off: grid 2000-03-31, 2000-09-30, 2001-03-31.
    # The first period starts on the grid (31 Mar), so it is regular. Stepping back
    # from 30 Sep instead of from the anchor would give 30 Mar and a false stub.
    s = gen(date(2000, 3, 31), date(2001, 3, 31), eom=False)
    assert s.accrual_dates() == [date(2000, 3, 31), date(2000, 9, 30), date(2001, 3, 31)]
    assert s.periods[0].notional == (date(2000, 3, 31), date(2000, 9, 30))
    assert not s.periods[0].is_stub


def test_payment_dates_adjusted_across_weekend_and_holiday():
    # Holiday on Mon 2024-06-17. Following:
    #   2024-06-15 Sat -> Mon 17 is a holiday -> Tue 2024-06-18
    #   2024-12-15 Sun -> Mon 2024-12-16
    #   2025-06-15 Sun -> Mon 2025-06-16
    #   2025-12-15 Mon -> unchanged
    cal = HolidayCalendar.from_dates("test", [date(2024, 6, 17)])
    s = gen(date(2023, 12, 15), date(2025, 12, 15), cal=cal, bdc=BDC.FOLLOWING)
    assert [p.payment_date for p in s.periods] == [
        date(2024, 6, 18), date(2024, 12, 16), date(2025, 6, 16), date(2025, 12, 15),
    ]
    # Accrual dates stay unadjusted.
    assert [p.accrual_end for p in s.periods] == [
        date(2024, 6, 15), date(2024, 12, 15), date(2025, 6, 15), date(2025, 12, 15),
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(issue=date(2025, 1, 1), maturity=date(2024, 1, 1)),
        dict(issue=date(2025, 1, 1), maturity=date(2025, 1, 1)),
        dict(issue=date(2024, 1, 1), maturity=date(2026, 1, 1), freq=3),
        dict(issue=date(2024, 1, 1), maturity=date(2026, 1, 1), first_coupon=date(2024, 1, 1)),
        dict(issue=date(2024, 1, 1), maturity=date(2026, 1, 1), penultimate_coupon=date(2026, 1, 1)),
        dict(issue=date(2024, 1, 1), maturity=date(2026, 1, 1), penultimate_coupon=date(2024, 1, 1)),
    ],
)
def test_invalid_inputs_raise(kwargs):
    with pytest.raises(ValueError):
        gen(**kwargs)


# ---------------------------------------------------------------- QuantLib cross-check

_FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}


def qd(d):
    return ql.Date(d.day, d.month, d.year)


def pyd(d):
    return date(d.year(), d.month(), d.dayOfMonth())


month_end = st.builds(
    lambda y, m: add_months(date(y, m, 1), 1) - timedelta(days=1), st.integers(2000, 2050), st.integers(1, 12)
)


@settings(max_examples=400, deadline=None)
@given(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2050, 12, 31)),
    st.one_of(st.integers(20, 4000), st.none()),
    month_end,
    st.sampled_from([1, 2, 4, 12]),
    st.booleans(),
    st.one_of(st.none(), st.integers(1, 360)),
)
def test_unadjusted_dates_match_quantlib(issue, length, maturity_me, freq, eom, back_stub_days):
    # Half the cases use a month-end maturity so the EOM rule is exercised.
    maturity = issue + timedelta(days=length) if length is not None else maturity_me
    assume(maturity > issue + timedelta(days=1))
    penultimate = None
    if back_stub_days is not None:
        penultimate = maturity - timedelta(days=back_stub_days)
        assume(penultimate > issue)

    ours = gen(issue, maturity, freq=freq, eom=eom, penultimate_coupon=penultimate).accrual_dates()
    ref = ql.Schedule(
        qd(issue), qd(maturity), ql.Period(_FREQ[freq]), ql.NullCalendar(),
        ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, eom,
        ql.Date(), qd(penultimate) if penultimate else ql.Date(),
    )
    assert ours == [pyd(d) for d in ref.dates()]


@settings(max_examples=200, deadline=None)
@given(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2050, 12, 31)),
    st.integers(60, 4000),
    st.sampled_from([1, 2, 4, 12]),
    st.sampled_from([BDC.FOLLOWING, BDC.MODIFIED_FOLLOWING, BDC.PRECEDING]),
)
def test_payment_dates_match_quantlib_adjustment(issue, length, freq, bdc):
    maturity = issue + timedelta(days=length)
    ours = gen(issue, maturity, freq=freq, eom=False, bdc=bdc)
    conv = {BDC.FOLLOWING: ql.Following, BDC.MODIFIED_FOLLOWING: ql.ModifiedFollowing, BDC.PRECEDING: ql.Preceding}[bdc]
    cal = ql.WeekendsOnly()
    assert [p.payment_date for p in ours.periods] == [
        pyd(cal.adjust(qd(p.accrual_end), conv)) for p in ours.periods
    ]

"""Business-day adjustment tests.

Weekdays were checked independently (Python's datetime.strftime('%a')):
2024-06-15 Sat, 2024-06-17 Mon, 2024-08-31 Sat, 2024-06-01 Sat, 2024-05-31 Fri.
"""

from datetime import date, timedelta

import pytest
import QuantLib as ql
from hypothesis import given, settings
from hypothesis import strategies as st

from bondpricer.calendars import BusinessDayConvention as BDC
from bondpricer.calendars import HolidayCalendar

WEEKENDS = HolidayCalendar()


def test_business_day_is_unchanged():
    d = date(2024, 6, 14)  # Friday
    for conv in BDC:
        assert WEEKENDS.adjust(d, conv) == d


def test_weekend_following_and_preceding():
    sat = date(2024, 6, 15)
    assert WEEKENDS.adjust(sat, BDC.FOLLOWING) == date(2024, 6, 17)  # Monday
    assert WEEKENDS.adjust(sat, BDC.PRECEDING) == date(2024, 6, 14)  # Friday
    assert WEEKENDS.adjust(sat, BDC.UNADJUSTED) == sat


def test_holiday_after_weekend_pushes_following_further():
    # Monday 17 Jun is a holiday, so Saturday rolls to Tuesday 18 Jun.
    cal = HolidayCalendar.from_dates("test", [date(2024, 6, 17)])
    assert cal.adjust(date(2024, 6, 15), BDC.FOLLOWING) == date(2024, 6, 18)
    assert not cal.is_business_day(date(2024, 6, 17))


def test_holiday_on_weekday():
    # Wednesday 25 Dec 2024 as a holiday: Following -> Thu 26, Preceding -> Tue 24.
    cal = HolidayCalendar.from_dates("test", [date(2024, 12, 25)])
    assert cal.adjust(date(2024, 12, 25), BDC.FOLLOWING) == date(2024, 12, 26)
    assert cal.adjust(date(2024, 12, 25), BDC.PRECEDING) == date(2024, 12, 24)


def test_modified_following_stays_in_month():
    # Sat 31 Aug 2024: Following would give Mon 2 Sep (next month) so it goes back to Fri 30 Aug.
    sat = date(2024, 8, 31)
    assert WEEKENDS.adjust(sat, BDC.FOLLOWING) == date(2024, 9, 2)
    assert WEEKENDS.adjust(sat, BDC.MODIFIED_FOLLOWING) == date(2024, 8, 30)


def test_modified_preceding_stays_in_month():
    # Sat 1 Jun 2024: Preceding gives Fri 31 May (previous month) so it goes forward to Mon 3 Jun.
    sat = date(2024, 6, 1)
    assert WEEKENDS.adjust(sat, BDC.PRECEDING) == date(2024, 5, 31)
    assert WEEKENDS.adjust(sat, BDC.MODIFIED_PRECEDING) == date(2024, 6, 3)


def test_unknown_convention_raises():
    with pytest.raises(ValueError):
        WEEKENDS.adjust(date(2024, 6, 15), "Nearest")


def test_calendar_with_no_business_days_raises():
    every_day = [date(2024, 1, 1) + timedelta(days=i) for i in range(800)]
    cal = HolidayCalendar.from_dates("closed", every_day)
    with pytest.raises(ValueError):
        cal.adjust(date(2024, 6, 3), BDC.FOLLOWING)


_QL_BDC = {
    BDC.UNADJUSTED: ql.Unadjusted,
    BDC.FOLLOWING: ql.Following,
    BDC.MODIFIED_FOLLOWING: ql.ModifiedFollowing,
    BDC.PRECEDING: ql.Preceding,
    BDC.MODIFIED_PRECEDING: ql.ModifiedPreceding,
}


@settings(max_examples=300, deadline=None)
@given(
    st.dates(min_value=date(2000, 1, 1), max_value=date(2060, 12, 31)),
    st.lists(st.integers(-10, 10), max_size=6),
    st.sampled_from(list(BDC)),
)
def test_matches_quantlib_bespoke_calendar(d, offsets, conv):
    holidays = {d + timedelta(days=o) for o in offsets}
    cal = HolidayCalendar.from_dates("h", holidays)

    ref = ql.BespokeCalendar("ref")
    ref.addWeekend(ql.Saturday)
    ref.addWeekend(ql.Sunday)
    for h in holidays:
        ref.addHoliday(ql.Date(h.day, h.month, h.year))
    got = ref.adjust(ql.Date(d.day, d.month, d.year), _QL_BDC[conv])
    assert cal.adjust(d, conv) == date(got.year(), got.month(), got.dayOfMonth())

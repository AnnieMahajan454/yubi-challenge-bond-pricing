"""Coupon schedule generation (backward from maturity).

Accrual dates are unadjusted; payment dates are the accrual end dates moved
to a business day with the bond's business-day convention.

Stubs:
  * no ``first_coupon``: if the issue date is not on the roll grid, the first
    period is a short front stub.
  * ``first_coupon`` given: the first period runs from issue to that date and
    may be short or long. The regular grid must land exactly on it.
  * ``penultimate_coupon`` given: the last period runs from that date to
    maturity (a back stub) and the regular grid is rolled from it instead.

End-of-month rule: when ``eom`` is true and the roll anchor (maturity, or the
penultimate date) is the last day of its month, every generated date is the
last day of its month. Otherwise the anchor's day of month is kept, capped at
the month length. Each date is computed from the anchor directly, so a capped
day (e.g. 28 Feb) never leaks into later months.
"""

from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date

from .calendars import BusinessDayConvention, HolidayCalendar

VALID_FREQUENCIES = (1, 2, 4, 12)


def is_end_of_month(d: date) -> bool:
    return d.day == _cal.monthrange(d.year, d.month)[1]


def add_months(d: date, months: int, eom: bool = False) -> date:
    """Shift ``d`` by a number of months.

    With ``eom`` true the result is the last day of the target month.
    Otherwise the day of month is kept, capped at the month length.
    """
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = _cal.monthrange(y, m)[1]
    return date(y, m, last if eom else min(d.day, last))


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    accrual_start: date  # unadjusted
    accrual_end: date  # unadjusted
    payment_date: date  # business-day adjusted
    # Notional regular-period boundaries covering this period, oldest first.
    # A regular period has two dates (its own start and end); a short stub has
    # the one notional period that contains it; a long stub has several.
    notional: tuple[date, ...]
    is_stub: bool


@dataclass(frozen=True, slots=True)
class Schedule:
    periods: tuple[CouponPeriod, ...]
    frequency: int

    @property
    def months(self) -> int:
        return 12 // self.frequency

    def accrual_dates(self) -> list[date]:
        return [self.periods[0].accrual_start] + [p.accrual_end for p in self.periods]


def _roll_back(anchor: date, stop: date, months: int, eom: bool) -> tuple[list[date], date]:
    """Dates anchor, anchor-1p, ... strictly after ``stop`` (newest first), plus
    the first grid date on or before ``stop``."""
    use_eom = eom and is_end_of_month(anchor)
    out = [anchor]
    k = 1
    while True:
        d = add_months(anchor, -k * months, use_eom)
        if d <= stop:
            return out, d
        out.append(d)
        k += 1


def _notional_back(anchor: date, k_end: int, start: date, months: int, use_eom: bool) -> tuple[date, ...]:
    """Notional grid dates from grid index ``k_end`` going back until one is on or
    before ``start``. Dates are computed from the anchor, never from each other,
    so a capped day (30 Sep from 31 Mar) does not drift into the notional period."""
    k = k_end
    out = [add_months(anchor, -k * months, use_eom)]
    while out[-1] > start:
        k += 1
        out.append(add_months(anchor, -k * months, use_eom))
    return tuple(reversed(out))


def _notional_forward(start: date, end: date, months: int, use_eom: bool) -> tuple[date, ...]:
    out = [start]
    k = 1
    while out[-1] < end:
        out.append(add_months(start, k * months, use_eom))
        k += 1
    return tuple(out)


def generate_schedule(
    issue: date,
    maturity: date,
    frequency: int,
    calendar: HolidayCalendar,
    convention: BusinessDayConvention,
    eom: bool = True,
    first_coupon: date | None = None,
    penultimate_coupon: date | None = None,
) -> Schedule:
    if frequency not in VALID_FREQUENCIES:
        raise ValueError(f"frequency must be one of {VALID_FREQUENCIES}, got {frequency}")
    if maturity <= issue:
        raise ValueError(f"maturity {maturity} must be after issue date {issue}")
    if first_coupon is not None and not issue < first_coupon <= maturity:
        raise ValueError(f"first coupon {first_coupon} must be in ({issue}, {maturity}]")
    if penultimate_coupon is not None:
        if not issue < penultimate_coupon < maturity:
            raise ValueError(
                f"penultimate coupon {penultimate_coupon} must be in ({issue}, {maturity})"
            )
        if first_coupon is not None and penultimate_coupon < first_coupon:
            raise ValueError("penultimate coupon is before first coupon")

    months = 12 // frequency
    anchor = penultimate_coupon or maturity
    use_eom = eom and is_end_of_month(anchor)
    boundary = first_coupon or issue

    if anchor == boundary:
        grid, overshoot = [anchor], None
    else:
        grid, overshoot = _roll_back(anchor, boundary, months, eom)
        if first_coupon is not None and overshoot != first_coupon:
            raise ValueError(
                f"first coupon {first_coupon} is not on the coupon grid rolled back "
                f"from {anchor} (nearest grid date {overshoot})"
            )
    # grid holds regular dates newest first, all strictly after the boundary.
    dates = [issue]
    # Grid index (periods back from the anchor) of the first period's end date.
    first_end_k = len(grid) - 1
    if first_coupon is not None and first_coupon != grid[-1]:
        dates.append(first_coupon)
        first_end_k = len(grid)
    dates.extend(reversed(grid))
    if penultimate_coupon is not None:
        dates.append(maturity)

    periods = []
    last_index = len(dates) - 2
    for i, (start, end) in enumerate(zip(dates, dates[1:])):
        is_back_stub = penultimate_coupon is not None and i == last_index
        if is_back_stub:
            notional = _notional_forward(start, end, months, use_eom)
            regular = len(notional) == 2 and notional[-1] == end
        elif i == 0:
            notional = _notional_back(anchor, first_end_k, start, months, use_eom)
            regular = len(notional) == 2 and notional[0] == start
        else:
            notional = (start, end)
            regular = True
        periods.append(
            CouponPeriod(
                accrual_start=start,
                accrual_end=end,
                payment_date=calendar.adjust(end, convention),
                notional=notional,
                is_stub=not regular,
            )
        )
    return Schedule(periods=tuple(periods), frequency=frequency)

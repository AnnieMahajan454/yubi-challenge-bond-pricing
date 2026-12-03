"""Day-count conventions.

Every convention is a separate function returning an exact ``Decimal`` year
fraction. Day counts are integers, so the only rounding is the final division,
done in a fixed 34-digit context so results do not depend on the caller's
global ``decimal`` settings.

Conventions:
    ACT/360          actual days / 360
    ACT/365F         actual days / 365
    30/360 US        SIFMA "30/360 US" with the February end-of-month rules
    30/360 BB        ISDA 2006 "30/360 Bond Basis" (no February rule)
    ACT/ACT ICMA     actual days / (frequency * actual days in reference period)
"""

from __future__ import annotations

import calendar as _cal
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal
from enum import Enum

CTX = Context(prec=34, rounding=ROUND_HALF_EVEN)


class DayCount(str, Enum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    THIRTY_360_US = "30/360 US"
    THIRTY_360_BB = "30/360 BB"
    ACT_ACT_ICMA = "ACT/ACT ICMA"


def _check_order(start: date, end: date) -> None:
    if end < start:
        raise ValueError(f"day count end date {end} is before start date {start}")


def actual_days(start: date, end: date) -> int:
    _check_order(start, end)
    return (end - start).days


def act_360(start: date, end: date) -> Decimal:
    return CTX.divide(Decimal(actual_days(start, end)), Decimal(360))


def act_365_fixed(start: date, end: date) -> Decimal:
    return CTX.divide(Decimal(actual_days(start, end)), Decimal(365))


def _is_last_of_february(d: date) -> bool:
    return d.month == 2 and d.day == _cal.monthrange(d.year, 2)[1]


def _thirty_360_days(y1: int, m1: int, d1: int, y2: int, m2: int, d2: int) -> int:
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)


def thirty_360_us_days(start: date, end: date, eom: bool = True) -> int:
    """Day count under SIFMA 30/360 US.

    Rules, applied in this order:
      1. if eom and start and end are both the last day of February, D2 = 30
      2. if eom and start is the last day of February, D1 = 30
      3. if D2 == 31 and D1 >= 30, D2 = 30
      4. if D1 == 31, D1 = 30
    ``eom`` says whether the bond follows the end-of-month rule; SIFMA applies
    the February adjustments only in that case.
    """
    _check_order(start, end)
    d1, d2 = start.day, end.day
    if eom and _is_last_of_february(start):
        if _is_last_of_february(end):
            d2 = 30
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30
    return _thirty_360_days(start.year, start.month, d1, end.year, end.month, d2)


def thirty_360_us(start: date, end: date, eom: bool = True) -> Decimal:
    return CTX.divide(Decimal(thirty_360_us_days(start, end, eom)), Decimal(360))


def thirty_360_bond_basis_days(start: date, end: date) -> int:
    """Day count under ISDA 2006 30/360 Bond Basis.

    D1 = min(D1, 30); if D1 (after adjustment) is 30 and D2 == 31, D2 = 30.
    """
    _check_order(start, end)
    d1, d2 = start.day, end.day
    if d1 == 31:
        d1 = 30
    if d2 == 31 and d1 == 30:
        d2 = 30
    return _thirty_360_days(start.year, start.month, d1, end.year, end.month, d2)


def thirty_360_bond_basis(start: date, end: date) -> Decimal:
    return CTX.divide(Decimal(thirty_360_bond_basis_days(start, end)), Decimal(360))


def act_act_icma(
    start: date, end: date, ref_start: date, ref_end: date, frequency: int
) -> Decimal:
    """ACT/ACT ICMA year fraction for a span inside one reference period.

    fraction = days(start, end) / (frequency * days(ref_start, ref_end))

    The span [start, end] must lie inside [ref_start, ref_end]. Stub periods
    that cover more than one notional period are split by the caller
    (see ``accrual_fraction`` in the pricing module).
    """
    if frequency <= 0:
        raise ValueError(f"frequency must be positive, got {frequency}")
    _check_order(start, end)
    if ref_end <= ref_start:
        raise ValueError(f"reference period {ref_start}..{ref_end} is empty")
    if start < ref_start or end > ref_end:
        raise ValueError(
            f"span {start}..{end} is outside reference period {ref_start}..{ref_end}"
        )
    num = Decimal((end - start).days)
    den = Decimal(frequency * (ref_end - ref_start).days)
    return CTX.divide(num, den)


def day_count_days(convention: DayCount, start: date, end: date, eom: bool = True) -> int:
    """Number of days between two dates under a convention (the numerator)."""
    convention = DayCount(convention)
    if convention is DayCount.THIRTY_360_US:
        return thirty_360_us_days(start, end, eom)
    if convention is DayCount.THIRTY_360_BB:
        return thirty_360_bond_basis_days(start, end)
    return actual_days(start, end)

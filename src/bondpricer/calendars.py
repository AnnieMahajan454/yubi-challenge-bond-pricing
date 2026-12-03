"""Business-day calendar and date-adjustment rules.

A calendar is Saturday/Sunday weekends plus an explicit holiday set supplied
by the caller (from input data). No holiday tables are built into the library.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Iterable


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "Unadjusted"
    FOLLOWING = "Following"
    MODIFIED_FOLLOWING = "ModifiedFollowing"
    PRECEDING = "Preceding"
    MODIFIED_PRECEDING = "ModifiedPreceding"


@dataclass(frozen=True)
class HolidayCalendar:
    name: str = "WeekendsOnly"
    holidays: frozenset[date] = field(default_factory=frozenset)

    @classmethod
    def from_dates(cls, name: str, holidays: Iterable[date]) -> "HolidayCalendar":
        return cls(name=name, holidays=frozenset(holidays))

    def is_business_day(self, d: date) -> bool:
        return d.weekday() < 5 and d not in self.holidays

    def adjust(self, d: date, convention: BusinessDayConvention) -> date:
        convention = BusinessDayConvention(convention)
        if convention is BusinessDayConvention.UNADJUSTED or self.is_business_day(d):
            return d
        if convention is BusinessDayConvention.FOLLOWING:
            return self._roll(d, 1)
        if convention is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if convention is BusinessDayConvention.MODIFIED_FOLLOWING:
            nxt = self._roll(d, 1)
            return nxt if nxt.month == d.month else self._roll(d, -1)
        if convention is BusinessDayConvention.MODIFIED_PRECEDING:
            prv = self._roll(d, -1)
            return prv if prv.month == d.month else self._roll(d, 1)
        raise ValueError(f"unsupported business-day convention {convention!r}")

    def _roll(self, d: date, step: int) -> date:
        one = timedelta(days=step)
        d += one
        # A run of more than a year of non-business days means bad input.
        for _ in range(366):
            if self.is_business_day(d):
                return d
            d += one
        raise ValueError(f"calendar {self.name!r} has no business day near {d}")


_BDC_ALIASES = {
    "UNADJUSTED": BusinessDayConvention.UNADJUSTED,
    "NONE": BusinessDayConvention.UNADJUSTED,
    "FOLLOWING": BusinessDayConvention.FOLLOWING,
    "F": BusinessDayConvention.FOLLOWING,
    "MODIFIEDFOLLOWING": BusinessDayConvention.MODIFIED_FOLLOWING,
    "MODFOLLOWING": BusinessDayConvention.MODIFIED_FOLLOWING,
    "MF": BusinessDayConvention.MODIFIED_FOLLOWING,
    "PRECEDING": BusinessDayConvention.PRECEDING,
    "P": BusinessDayConvention.PRECEDING,
    "MODIFIEDPRECEDING": BusinessDayConvention.MODIFIED_PRECEDING,
    "MODPRECEDING": BusinessDayConvention.MODIFIED_PRECEDING,
    "MP": BusinessDayConvention.MODIFIED_PRECEDING,
}


def parse_business_day_convention(name: str | BusinessDayConvention) -> BusinessDayConvention:
    """Map a convention name to the enum, ignoring case, spaces, '-' and '_'
    ('Modified Following', 'modified_following' and 'MF' are the same)."""
    if isinstance(name, BusinessDayConvention):
        return name
    key = "".join(ch for ch in str(name).upper() if ch.isalnum())
    if key in _BDC_ALIASES:
        return _BDC_ALIASES[key]
    raise ValueError(
        f"unknown business-day convention {name!r}; expected one of "
        f"{', '.join(c.value for c in BusinessDayConvention)}"
    )

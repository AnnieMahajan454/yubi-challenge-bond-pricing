"""Fixed-rate bond term sheet."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import cached_property

from .calendars import BusinessDayConvention, HolidayCalendar, parse_business_day_convention
from .daycount import CTX, DayCount, parse_day_count
from .schedule import VALID_FREQUENCIES, Schedule, generate_schedule


class TermSheetError(ValueError):
    """Raised when a term sheet is not a valid fixed-rate bond."""


def _decimal(name: str, value) -> Decimal:
    if isinstance(value, float):
        # Floats carry binary noise (0.1 -> 0.1000000000000000055...). Take the
        # shortest repr, which is what the user typed.
        value = repr(value)
    try:
        d = Decimal(value)
    except Exception as exc:  # decimal.InvalidOperation, TypeError
        raise TermSheetError(f"{name} is not a number: {value!r}") from exc
    if not d.is_finite():
        raise TermSheetError(f"{name} must be finite, got {value!r}")
    return d


@dataclass(frozen=True)
class FixedRateBond:
    """A plain fixed-coupon bond.

    face_value      principal amount, > 0
    coupon_rate     annual rate as a fraction (0.0725 for 7.25%), >= 0
    frequency       coupons per year: 1, 2, 4 or 12
    redemption      redemption price per 100 of face, > 0 (100 = par)
    eom             end-of-month rule for the schedule and for 30/360 US
    """

    identifier: str
    face_value: Decimal
    coupon_rate: Decimal
    frequency: int
    issue_date: date
    maturity_date: date
    day_count: DayCount
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: HolidayCalendar = field(default_factory=HolidayCalendar)
    redemption: Decimal = Decimal(100)
    eom: bool = True
    first_coupon: date | None = None
    penultimate_coupon: date | None = None

    def __post_init__(self) -> None:
        set_ = lambda k, v: object.__setattr__(self, k, v)  # noqa: E731 (frozen dataclass)
        set_("face_value", _decimal("face_value", self.face_value))
        set_("coupon_rate", _decimal("coupon_rate", self.coupon_rate))
        set_("redemption", _decimal("redemption", self.redemption))
        try:
            set_("day_count", parse_day_count(self.day_count))
        except ValueError as exc:
            raise TermSheetError(str(exc)) from exc
        try:
            set_("business_day_convention", parse_business_day_convention(self.business_day_convention))
        except ValueError as exc:
            raise TermSheetError(str(exc)) from exc

        if self.face_value <= 0:
            raise TermSheetError(f"face_value must be positive, got {self.face_value}")
        if self.coupon_rate < 0:
            raise TermSheetError(f"coupon_rate must not be negative, got {self.coupon_rate}")
        if self.redemption <= 0:
            raise TermSheetError(f"redemption must be positive, got {self.redemption}")
        if isinstance(self.frequency, bool) or self.frequency not in VALID_FREQUENCIES:
            raise TermSheetError(f"frequency must be one of {VALID_FREQUENCIES}, got {self.frequency!r}")
        for name in ("issue_date", "maturity_date", "first_coupon", "penultimate_coupon"):
            v = getattr(self, name)
            if v is not None and not isinstance(v, date):
                raise TermSheetError(f"{name} must be a date, got {v!r}")
        if self.maturity_date <= self.issue_date:
            raise TermSheetError(
                f"maturity_date {self.maturity_date} must be after issue_date {self.issue_date}"
            )
        # Build the schedule now so a bad stub date fails at construction.
        try:
            self.schedule
        except ValueError as exc:
            raise TermSheetError(str(exc)) from exc

    @cached_property
    def schedule(self) -> Schedule:
        return generate_schedule(
            self.issue_date,
            self.maturity_date,
            self.frequency,
            self.calendar,
            self.business_day_convention,
            self.eom,
            self.first_coupon,
            self.penultimate_coupon,
        )

    # Derived data (the schedule and the pricing module's period cache) lives in
    # __dict__ next to the fields. It is left out of the pickled form so that
    # sending a bond to a worker process ships only the term sheet; the worker
    # rebuilds the schedule on first use.
    _DERIVED = ("schedule", "_period_table")

    def __getstate__(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k not in self._DERIVED}

    def __setstate__(self, state: dict) -> None:
        self.__dict__.update(state)

    @property
    def redemption_amount(self) -> Decimal:
        return CTX.divide(CTX.multiply(self.face_value, self.redemption), Decimal(100))

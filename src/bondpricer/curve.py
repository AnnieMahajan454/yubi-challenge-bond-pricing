"""Zero-curve pricing: discount each cash flow off a term structure.

Curve: continuously compounded zero rates z(t) at pillar times t (years,
ACT/365F from the curve's reference date), linearly interpolated in z, held
flat beyond the first and last pillars. Discount factor D(t) = exp(-(z(t)+s)·t)
for a parallel z-spread s.

Bond dirty price at settlement S (per 100 face):

    P = sum over remaining cash flows of  a_i · D(t_i) / D(t_S)

with t_i measured to the business-day-adjusted *payment* date (the date the
money actually moves) and t_S to settlement, so a curve dated before
settlement discounts forward correctly. Cash flows are the same exact amounts
used by yield pricing; only the discounting differs.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date

from .daycount import CTX, act_365_fixed
from .instrument import FixedRateBond
from .pricing import HUNDRED, PricingError, _check_settlement, _current_index, _table


class CurveError(ValueError):
    """An invalid curve definition."""


@dataclass(frozen=True)
class ZeroCurve:
    name: str
    reference_date: date
    times: tuple[float, ...]  # years, ACT/365F from reference_date, strictly increasing
    rates: tuple[float, ...]  # continuously compounded zero rates (0.05 = 5%)

    def __post_init__(self) -> None:
        if not self.times or len(self.times) != len(self.rates):
            raise CurveError(f"curve {self.name!r}: need matching, non-empty times and rates")
        if any(not math.isfinite(x) for x in (*self.times, *self.rates)):
            raise CurveError(f"curve {self.name!r}: times and rates must be finite")
        if self.times[0] < 0 or any(b <= a for a, b in zip(self.times, self.times[1:])):
            raise CurveError(f"curve {self.name!r}: pillar times must be >= 0 and strictly increasing")

    @classmethod
    def from_pillars(cls, name: str, reference_date: date, pillars) -> "ZeroCurve":
        """``pillars`` is an iterable of (time_in_years, zero_rate); order does not matter."""
        pts = sorted((float(t), float(r)) for t, r in pillars)
        return cls(name, reference_date, tuple(t for t, _ in pts), tuple(r for _, r in pts))

    def zero_rate(self, t: float) -> float:
        ts, rs = self.times, self.rates
        if t <= ts[0]:
            return rs[0]
        if t >= ts[-1]:
            return rs[-1]
        i = bisect_right(ts, t)
        t0, t1 = ts[i - 1], ts[i]
        return rs[i - 1] + (rs[i] - rs[i - 1]) * (t - t0) / (t1 - t0)

    def time(self, d: date) -> float:
        if d < self.reference_date:
            raise CurveError(f"curve {self.name!r} starts {self.reference_date}, cannot discount {d}")
        return float(act_365_fixed(self.reference_date, d))

    def discount(self, d: date, spread: float = 0.0) -> float:
        t = self.time(d)
        return math.exp(-(self.zero_rate(t) + spread) * t)


def curve_dirty_price(bond: FixedRateBond, settlement: date, curve: ZeroCurve, spread: float = 0.0) -> float:
    """Dirty price per 100 face from a zero curve plus a parallel z-spread."""
    _check_settlement(bond, settlement)
    if not math.isfinite(spread):
        raise PricingError(f"z-spread must be finite, got {spread}")
    try:
        df_settle = curve.discount(settlement, spread)
    except CurveError as exc:
        raise PricingError(str(exc)) from exc
    tab = _table(bond)
    periods = bond.schedule.periods
    scale = CTX.divide(HUNDRED, bond.face_value)
    last = len(periods) - 1
    terms = []
    for k in range(_current_index(bond, settlement), last + 1):
        pay = periods[k].payment_date
        if pay < settlement:
            raise PricingError(
                f"coupon accruing to {periods[k].accrual_end} is paid on {pay}, before settlement "
                f"{settlement}; settlement falls between a business-day-adjusted payment and its accrual end"
            )
        amount = float(CTX.multiply(tab.final_flow(bond) if k == last else tab.coupon(bond, k), scale))
        terms.append(amount * curve.discount(pay, spread))
    return math.fsum(terms) / df_settle

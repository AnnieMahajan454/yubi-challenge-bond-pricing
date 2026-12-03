"""Cash flows, accrued interest, price from yield and yield from price.

Conventions (see README for the reasoning):

* Coupon amount = face * rate * year fraction of the accrual period under the
  bond's day count. ACT/ACT ICMA stubs are measured against their notional
  periods. Amounts are ``Decimal`` computed in a fixed 34-digit context
  (daycount.CTX), independent of the caller's decimal context. No rounding
  to currency units is applied.
* Accrued interest = face * rate * year fraction(accrual start, settlement).
* Yield is compounded at the coupon frequency f. A cash flow whose accrual
  period ends after t coupon periods is discounted by (1 + y/f) ** -t.
  Time is counted on unadjusted coupon dates in coupon periods:
    - 30/360 conventions: 30/360 days / (360/f)
    - ACT conventions:    actual days / actual days in the notional period
  For the current period, t = (whole period) - (accrued part), so the
  remaining fraction w and the accrued fraction add up to one period.
* Prices are per 100 of face value. Discounting runs in IEEE double precision
  (about 15-16 significant digits); cash flows and day counts are Decimal and
  converted once.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .daycount import (
    CTX,
    DayCount,
    act_360,
    act_365_fixed,
    thirty_360_bond_basis_days,
    thirty_360_us_days,
)
from .instrument import FixedRateBond
from .schedule import CouponPeriod

HUNDRED = Decimal(100)


class PricingError(ValueError):
    """Raised for inputs that cannot be priced (e.g. settlement outside the bond's life)."""


class YieldSolveError(PricingError):
    """Raised when the yield solver cannot bracket or converge on a root."""


# ----------------------------------------------------------------- day counting


def _icma_split(period: CouponPeriod, start: date, end: date) -> Decimal:
    """Sum over notional sub-periods of days(span) / days(notional period)."""
    total = Decimal(0)
    n = period.notional
    for a, b in zip(n, n[1:]):
        lo, hi = max(start, a), min(end, b)
        if lo < hi:
            total = CTX.add(total, CTX.divide(Decimal((hi - lo).days), Decimal((b - a).days)))
    return total


def _thirty_days(bond: FixedRateBond, start: date, end: date) -> int:
    if bond.day_count is DayCount.THIRTY_360_US:
        return thirty_360_us_days(start, end, bond.eom)
    return thirty_360_bond_basis_days(start, end)


def year_fraction(bond: FixedRateBond, period: CouponPeriod, start: date, end: date) -> Decimal:
    """Year fraction of [start, end] (inside ``period``) under the bond's day count."""
    dc = bond.day_count
    if dc is DayCount.ACT_360:
        return act_360(start, end)
    if dc is DayCount.ACT_365F:
        return act_365_fixed(start, end)
    if dc in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BB):
        return CTX.divide(Decimal(_thirty_days(bond, start, end)), Decimal(360))
    if dc is DayCount.ACT_ACT_ICMA:
        return CTX.divide(_icma_split(period, start, end), Decimal(bond.frequency))
    raise PricingError(f"unsupported day count {dc!r}")  # pragma: no cover


def period_count(bond: FixedRateBond, period: CouponPeriod, start: date, end: date) -> Decimal:
    """Length of [start, end] (inside ``period``) in coupon periods, for discounting."""
    if bond.day_count in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BB):
        return CTX.divide(Decimal(_thirty_days(bond, start, end) * bond.frequency), Decimal(360))
    return _icma_split(period, start, end)


# ----------------------------------------------------------------- cash flows


@dataclass(frozen=True)
class CashFlow:
    payment_date: date
    accrual_start: date
    accrual_end: date
    amount: Decimal
    kind: str  # "coupon" or "redemption"


def _interest(bond: FixedRateBond, yf: Decimal) -> Decimal:
    return CTX.multiply(CTX.multiply(bond.face_value, bond.coupon_rate), yf)


def coupon_amount(bond: FixedRateBond, period: CouponPeriod) -> Decimal:
    return _interest(bond, year_fraction(bond, period, period.accrual_start, period.accrual_end))


def cash_flows(bond: FixedRateBond) -> tuple[CashFlow, ...]:
    out = []
    tab = _table(bond)
    for k, p in enumerate(bond.schedule.periods):
        out.append(CashFlow(p.payment_date, p.accrual_start, p.accrual_end, tab.coupon(bond, k), "coupon"))
    last = bond.schedule.periods[-1]
    out.append(CashFlow(last.payment_date, last.accrual_start, last.accrual_end, bond.redemption_amount, "redemption"))
    return tuple(out)


def _check_settlement(bond: FixedRateBond, settlement: date) -> None:
    if not isinstance(settlement, date):
        raise PricingError(f"settlement must be a date, got {settlement!r}")
    if settlement < bond.issue_date:
        raise PricingError(f"settlement {settlement} is before issue date {bond.issue_date}")
    if settlement >= bond.maturity_date:
        raise PricingError(f"settlement {settlement} is on or after maturity {bond.maturity_date}")


class _PeriodTable:
    """Per-bond values that do not depend on the settlement date.

    Filled lazily, one period at a time, the first time a quote needs it, and
    reused by every later quote on the same bond. Each entry is computed with
    exactly the same Decimal operations as without the cache, so results are
    bit-for-bit unchanged; only repeated work is avoided. Filling is idempotent,
    so concurrent readers can at worst compute an entry twice.
    """

    __slots__ = ("ends", "lengths", "coupons", "last_flow")

    def __init__(self, bond: FixedRateBond):
        periods = bond.schedule.periods
        self.ends = tuple(p.accrual_end for p in periods)  # for binary search
        self.lengths: list[Decimal | None] = [None] * len(periods)  # in coupon periods
        self.coupons: list[Decimal | None] = [None] * len(periods)  # currency
        self.last_flow: Decimal | None = None  # final coupon + redemption

    def length(self, bond: FixedRateBond, k: int) -> Decimal:
        v = self.lengths[k]
        if v is None:
            p = bond.schedule.periods[k]
            v = self.lengths[k] = period_count(bond, p, p.accrual_start, p.accrual_end)
        return v

    def coupon(self, bond: FixedRateBond, k: int) -> Decimal:
        v = self.coupons[k]
        if v is None:
            v = self.coupons[k] = coupon_amount(bond, bond.schedule.periods[k])
        return v

    def final_flow(self, bond: FixedRateBond) -> Decimal:
        if self.last_flow is None:
            self.last_flow = CTX.add(self.coupon(bond, len(self.ends) - 1), bond.redemption_amount)
        return self.last_flow


def _table(bond: FixedRateBond) -> _PeriodTable:
    # Stored in the instance __dict__, as functools.cached_property does; equality,
    # hashing and repr of the frozen dataclass only look at its fields.
    table = bond.__dict__.get("_period_table")
    if table is None:
        table = bond.__dict__["_period_table"] = _PeriodTable(bond)
    return table


def _current_index(bond: FixedRateBond, settlement: date) -> int:
    """Index of the period with accrual_start <= settlement < accrual_end."""
    return bisect_right(_table(bond).ends, settlement)


current_period_index = _current_index


def _accrued(bond: FixedRateBond, i0: int, settlement: date) -> Decimal:
    p = bond.schedule.periods[i0]
    return _interest(bond, year_fraction(bond, p, p.accrual_start, settlement))


def accrued_interest(bond: FixedRateBond, settlement: date) -> Decimal:
    """Accrued interest in currency units at ``settlement``."""
    _check_settlement(bond, settlement)
    return _accrued(bond, _current_index(bond, settlement), settlement)


# ----------------------------------------------------------------- price / yield


@dataclass(frozen=True)
class DiscountedFlows:
    """Remaining cash flows prepared for repeated pricing at one settlement date.

    times are in coupon periods; amounts are per 100 of face.
    """

    frequency: int
    times: tuple[float, ...]
    amounts: tuple[float, ...]
    accrued: float  # per 100 of face
    accrued_amount: Decimal = Decimal(0)  # currency, exact

    def dirty_price(self, ytm: float) -> float:
        base = 1.0 + ytm / self.frequency
        if base <= 0.0 or not math.isfinite(base):
            raise PricingError(f"yield {ytm} is not above -{self.frequency} (1 + y/f must be positive)")
        log_base = math.log(base)
        try:
            return math.fsum(a * math.exp(-t * log_base) for t, a in zip(self.times, self.amounts))
        except OverflowError:  # yield very close to -f: price is effectively infinite
            return math.inf


def prepare(bond: FixedRateBond, settlement: date) -> DiscountedFlows:
    _check_settlement(bond, settlement)
    tab = _table(bond)
    periods = bond.schedule.periods
    i0 = _current_index(bond, settlement)
    scale = CTX.divide(HUNDRED, bond.face_value)
    p0 = periods[i0]
    last = len(periods) - 1

    # remaining part of the current period = whole period - accrued part
    t = CTX.subtract(tab.length(bond, i0), period_count(bond, p0, p0.accrual_start, settlement))
    times, amounts = [], []
    for k in range(i0, last + 1):
        if k > i0:
            t = CTX.add(t, tab.length(bond, k))
        amt = tab.final_flow(bond) if k == last else tab.coupon(bond, k)
        times.append(float(t))
        amounts.append(float(CTX.multiply(amt, scale)))
    accrued_amount = _accrued(bond, i0, settlement)
    return DiscountedFlows(
        bond.frequency, tuple(times), tuple(amounts),
        float(CTX.multiply(accrued_amount, scale)), accrued_amount,
    )


def dirty_price(bond: FixedRateBond, settlement: date, ytm: float) -> float:
    """Dirty price per 100 face for an annual yield ``ytm`` (0.07 = 7%)."""
    return prepare(bond, settlement).dirty_price(ytm)


def clean_price(bond: FixedRateBond, settlement: date, ytm: float) -> float:
    f = prepare(bond, settlement)
    return f.dirty_price(ytm) - f.accrued


# ----------------------------------------------------------------- root finder

DEFAULT_TOL = 1e-12  # absolute tolerance on the yield (1e-8 basis points)
DEFAULT_MAX_ITER = 100


def brent(func, lo: float, hi: float, tol: float = DEFAULT_TOL, max_iter: int = DEFAULT_MAX_ITER) -> float:
    """Brent's method (Brent 1973, 'zero') on a bracket where func changes sign.

    Stops when the bracket half-width is below ``tol`` (plus a few ulps of the
    root) or func is exactly zero. Raises YieldSolveError if ``max_iter``
    iterations pass first.
    """
    a, b = lo, hi
    fa, fb = func(a), func(b)
    if fa == 0.0:
        return a
    if fb == 0.0:
        return b
    if (fa > 0) == (fb > 0):
        raise YieldSolveError(f"root not bracketed: f({a})={fa}, f({b})={fb}")
    c, fc = a, fa
    d = e = b - a
    eps = 2.0 ** -52
    for _ in range(max_iter):
        if (fb > 0) == (fc > 0):
            c, fc = a, fa
            d = e = b - a
        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb
        tol1 = 2.0 * eps * abs(b) + 0.5 * tol
        xm = 0.5 * (c - b)
        if abs(xm) <= tol1 or fb == 0.0:
            return b
        if abs(e) >= tol1 and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:  # secant
                p = 2.0 * xm * s
                q = 1.0 - s
            else:  # inverse quadratic interpolation
                q = fa / fc
                r = fb / fc
                p = s * (2.0 * xm * q * (q - r) - (b - a) * (r - 1.0))
                q = (q - 1.0) * (r - 1.0) * (s - 1.0)
            if p > 0:
                q = -q
            p = abs(p)
            if 2.0 * p < min(3.0 * xm * q - abs(tol1 * q), abs(e * q)):
                e, d = d, p / q
            else:
                d = e = xm  # bisection
        else:
            d = e = xm
        a, fa = b, fb
        b += d if abs(d) > tol1 else math.copysign(tol1, xm)
        fb = func(b)
    raise YieldSolveError(f"yield solve did not converge in {max_iter} iterations")


def yield_from_dirty(flows: DiscountedFlows, target_dirty: float, tol: float = DEFAULT_TOL, max_iter: int = DEFAULT_MAX_ITER) -> float:
    if not math.isfinite(target_dirty) or target_dirty <= 0.0:
        raise YieldSolveError(f"dirty price must be positive and finite, got {target_dirty}")
    if all(t == 0.0 for t in flows.times):
        # e.g. 30/360 settlement on the 30th with the final coupon on the 31st: 0 days
        # remain, so the price is the same at every yield and no yield can be implied.
        raise YieldSolveError(
            "yield is undefined: every remaining cash flow is due at settlement under the "
            "bond's day count, so the price does not depend on the yield"
        )
    f = flows.frequency
    g = lambda y: flows.dirty_price(y) - target_dirty  # noqa: E731
    # Price falls as yield rises, so look for lo with g(lo) > 0 and hi with g(hi) < 0.
    lo, hi = -0.5, 1.0
    for _ in range(60):
        if g(hi) < 0:
            break
        hi *= 2.0
    else:
        raise YieldSolveError(f"no yield gives dirty price {target_dirty}: price too low to bracket")
    floor = -float(f)  # 1 + y/f must stay positive
    for _ in range(60):
        if g(lo) > 0:
            break
        lo = floor + (lo - floor) / 4.0  # step towards the floor without reaching it
    else:
        raise YieldSolveError(f"no yield gives dirty price {target_dirty}: price too high to bracket")
    return brent(g, lo, hi, tol, max_iter)


def yield_to_maturity(
    bond: FixedRateBond,
    settlement: date,
    clean: float,
    tol: float = DEFAULT_TOL,
    max_iter: int = DEFAULT_MAX_ITER,
) -> float:
    """Yield to maturity from a clean price per 100 face."""
    if not math.isfinite(clean) or clean <= 0.0:
        raise YieldSolveError(f"clean price must be positive and finite, got {clean}")
    flows = prepare(bond, settlement)
    return yield_from_dirty(flows, clean + flows.accrued, tol, max_iter)

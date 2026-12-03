"""Evaluate one market quote for one bond. Pure: no I/O."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .curve import ZeroCurve, curve_dirty_price
from .daycount import CTX
from .instrument import FixedRateBond
from .pricing import DEFAULT_MAX_ITER, DEFAULT_TOL, PricingError, current_period_index, prepare, yield_from_dirty
from .risk import risk_from_flows


@dataclass(frozen=True)
class Valuation:
    bond_id: str
    settlement: date
    quote_type: str
    quote: float
    clean_price: float  # per 100 face
    dirty_price: float  # per 100 face
    accrued_per_100: float
    accrued_amount: Decimal  # currency, exact
    ytm: float
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01_per_100: float
    dv01_amount: float  # currency, for the bond's face value
    next_payment_date: date


def value_quote(
    bond: FixedRateBond,
    settlement: date,
    quote_type: str,
    quote: float,
    tol: float = DEFAULT_TOL,
    max_iter: int = DEFAULT_MAX_ITER,
    curve: ZeroCurve | None = None,
) -> Valuation:
    """Value one quote.

    quote_type "yield":       quote is the yield; price follows.
    quote_type "clean_price": quote is the clean price; the yield is solved.
    quote_type "curve":       quote is a z-spread over ``curve``; the price comes from
                              discounting each cash flow off the curve, and the yield
                              and risk are then implied from that price.
    """
    flows = prepare(bond, settlement)
    if quote_type == "yield":
        ytm = quote
        dirty = flows.dirty_price(ytm)
        clean = dirty - flows.accrued
    elif quote_type == "clean_price":
        if not quote > 0.0:
            raise PricingError(f"clean price must be positive, got {quote}")
        clean = quote
        dirty = clean + flows.accrued
        ytm = yield_from_dirty(flows, dirty, tol, max_iter)
    elif quote_type == "curve":
        if curve is None:
            raise PricingError("quote type 'curve' needs a curve")
        dirty = curve_dirty_price(bond, settlement, curve, quote)
        clean = dirty - flows.accrued
        ytm = yield_from_dirty(flows, dirty, tol, max_iter)
    else:
        raise PricingError(f"unknown quote type {quote_type!r}")
    risk = risk_from_flows(flows, ytm)
    # The current period is the first whose accrual end is after settlement.
    next_pay = bond.schedule.periods[current_period_index(bond, settlement)].payment_date
    return Valuation(
        bond_id=bond.identifier,
        settlement=settlement,
        quote_type=quote_type,
        quote=quote,
        clean_price=clean,
        dirty_price=dirty,
        accrued_per_100=flows.accrued,
        accrued_amount=flows.accrued_amount,
        ytm=ytm,
        macaulay_duration=risk.macaulay_duration,
        modified_duration=risk.modified_duration,
        convexity=risk.convexity,
        dv01_per_100=risk.dv01,
        dv01_amount=risk.dv01 * float(CTX.divide(bond.face_value, Decimal(100))),
        next_payment_date=next_pay,
    )

"""Yield sensitivities: Macaulay and modified duration, convexity, DV01.

All measures are analytic derivatives of the same price function used in
pricing.py. With t_i the time of cash flow i in coupon periods, a_i its amount
per 100 face, f the frequency and v = 1 / (1 + y/f):

    P          = sum a_i v^t_i                         (dirty, per 100)
    dP/dy      = -(1/f) sum t_i a_i v^(t_i + 1)
    d2P/dy2    = (1/f^2) sum t_i (t_i + 1) a_i v^(t_i + 2)

    Macaulay   = (1/P) sum (t_i/f) a_i v^t_i           (years)
    Modified   = -(1/P) dP/dy = Macaulay / (1 + y/f)
    Convexity  = (1/P) d2P/dy2
    DV01       = -dP/dy * 0.0001                       (price change for -1bp, per 100 face)

"Price elasticity" in the problem statement is read as this sensitivity of
price to yield; no demand model is involved.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .instrument import FixedRateBond
from .pricing import DiscountedFlows, PricingError, prepare

BP = 1e-4


@dataclass(frozen=True)
class RiskMeasures:
    dirty_price: float  # per 100 face
    macaulay_duration: float  # years
    modified_duration: float  # years
    convexity: float  # years^2
    dv01: float  # per 100 face, price change for a 1bp fall in yield


def risk_from_flows(flows: DiscountedFlows, ytm: float) -> RiskMeasures:
    f = flows.frequency
    base = 1.0 + ytm / f
    if base <= 0.0 or not math.isfinite(base):
        raise PricingError(f"yield {ytm} is not above -{f} (1 + y/f must be positive)")
    log_v = -math.log(base)
    pv = [a * math.exp(t * log_v) for t, a in zip(flows.times, flows.amounts)]
    price = math.fsum(pv)
    if price <= 0.0:
        raise PricingError("risk measures need a positive price")
    mac = math.fsum(t * x for t, x in zip(flows.times, pv)) / (f * price)
    modified = mac / base
    conv = math.fsum(t * (t + 1.0) * x for t, x in zip(flows.times, pv)) / (f * f * base * base * price)
    return RiskMeasures(
        dirty_price=price,
        macaulay_duration=mac,
        modified_duration=modified,
        convexity=conv,
        dv01=modified * price * BP,
    )


def risk_measures(bond: FixedRateBond, settlement: date, ytm: float) -> RiskMeasures:
    return risk_from_flows(prepare(bond, settlement), ytm)

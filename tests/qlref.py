"""Builds the equivalent QuantLib bond for a FixedRateBond, used as an independent reference.

Mapping of our conventions onto QuantLib:
* Accrual uses unadjusted dates: Schedule on NullCalendar with Unadjusted.
* Discounting on unadjusted coupon dates: payment convention Unadjusted in
  QuantLib, so its cash-flow dates are the accrual end dates.
* Yield compounded at the coupon frequency, time measured
    - for 30/360 bonds with the bond's own 30/360 day counter
    - for ACT bonds with ActualActual(ISMA) and coupon reference periods
  so that QuantLib's discount time times f equals our period count.
* QuantLib's Thirty360.USA always applies the February rules, so only bonds
  with eom=True are comparable for 30/360 US.
"""

from __future__ import annotations

from datetime import date

import QuantLib as ql

from bondpricer.daycount import DayCount
from bondpricer.instrument import FixedRateBond

_FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}


def qd(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


def _ql_step(d: date, months: int, eom: bool) -> date:
    # QuantLib's calendar.advance(d, tenor, Unadjusted, endOfMonth) on NullCalendar.
    from bondpricer.schedule import add_months, is_end_of_month

    return add_months(d, months, eom and is_end_of_month(d))


def stub_reference_differs(bond: FixedRateBond) -> bool:
    """True where QuantLib's stub reference period differs from ours by design.

    QuantLib (1.44) sets a stub's reference period by stepping one tenor from
    the stub's own end (front stub) or start (back stub), and applies EOM to
    whichever date is a month end. We extend the bond's roll grid from the
    anchor instead, as ICMA defines notional periods. The two differ when the
    day of month was capped (e.g. 31 -> 30 Sep -> 30 Mar vs 31 Mar) or the
    anchor is not a month end but the stub date is (28 Feb in a non-leap year).
    Regular periods are unaffected. Cases with these stubs are covered by
    hand-computed tests instead.
    """
    months = 12 // bond.frequency
    periods = bond.schedule.periods
    first, last = periods[0], periods[-1]
    if first.is_stub:
        ql_dates = [first.accrual_end]
        while ql_dates[-1] > first.accrual_start:
            ql_dates.append(_ql_step(ql_dates[-1], -months, bond.eom))
        if tuple(reversed(ql_dates)) != first.notional:
            return True
    if bond.penultimate_coupon is not None and last.is_stub:
        ql_dates = [last.accrual_start]
        while ql_dates[-1] < last.accrual_end:
            ql_dates.append(_ql_step(ql_dates[-1], months, bond.eom))
        if tuple(ql_dates) != last.notional:
            return True
    return False


class QLBond:
    def __init__(self, bond: FixedRateBond):
        if bond.day_count is DayCount.THIRTY_360_US and not bond.eom:
            raise ValueError("QuantLib 30/360 USA has no eom=False variant")
        self.bond = bond
        self.freq = _FREQ[bond.frequency]
        self.schedule = ql.Schedule(
            qd(bond.issue_date), qd(bond.maturity_date), ql.Period(self.freq), ql.NullCalendar(),
            ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, bond.eom,
            qd(bond.first_coupon) if bond.first_coupon else ql.Date(),
            qd(bond.penultimate_coupon) if bond.penultimate_coupon else ql.Date(),
        )
        # Plain ISMA (no schedule): QuantLib then uses each coupon's own reference
        # period. The schedule-based form, ActualActual(ISMA, schedule), returned
        # 181/365 instead of 0.5 for a regular half-year when a schedule had both a
        # long front stub and a back stub (QuantLib 1.44), so it is not used.
        icma = ql.ActualActual(ql.ActualActual.ISMA)
        accrual_dc = {
            DayCount.ACT_360: ql.Actual360(),
            DayCount.ACT_365F: ql.Actual365Fixed(),
            DayCount.THIRTY_360_US: ql.Thirty360(ql.Thirty360.USA),
            DayCount.THIRTY_360_BB: ql.Thirty360(ql.Thirty360.BondBasis),
            DayCount.ACT_ACT_ICMA: icma,
        }[bond.day_count]
        self.yield_dc = (
            accrual_dc if bond.day_count in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BB) else icma
        )
        self.ql = ql.FixedRateBond(
            0, float(bond.face_value), self.schedule, [float(bond.coupon_rate)], accrual_dc,
            ql.Unadjusted, float(bond.redemption), qd(bond.issue_date),
        )

    def _rate(self, y: float) -> ql.InterestRate:
        return ql.InterestRate(y, self.yield_dc, ql.Compounded, self.freq)

    def _at(self, settlement: date) -> ql.Date:
        s = qd(settlement)
        ql.Settings.instance().evaluationDate = s
        return s

    def dirty_price(self, settlement: date, y: float) -> float:
        # The Python bindings expose no yield-based dirtyPrice, so use clean + accrued.
        return self.clean_price(settlement, y) + self.accrued_per_100(settlement)

    def clean_price(self, settlement: date, y: float) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.cleanPrice(self.ql, self._rate(y), s)

    def accrued_per_100(self, settlement: date) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.accruedAmount(self.ql, s)

    def ytm(self, settlement: date, clean: float) -> float:
        s = self._at(settlement)
        price = ql.BondPrice(clean, ql.BondPrice.Clean)
        return ql.BondFunctions.bondYield(
            self.ql, price, self.yield_dc, ql.Compounded, self.freq, s, 1e-14, 1000
        )

    def macaulay(self, settlement: date, y: float) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.duration(self.ql, self._rate(y), ql.Duration.Macaulay, s)

    def modified(self, settlement: date, y: float) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.duration(self.ql, self._rate(y), ql.Duration.Modified, s)

    def convexity(self, settlement: date, y: float) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.convexity(self.ql, self._rate(y), s)

    def bpv(self, settlement: date, y: float) -> float:
        s = self._at(settlement)
        return ql.BondFunctions.basisPointValue(self.ql, self._rate(y), s)

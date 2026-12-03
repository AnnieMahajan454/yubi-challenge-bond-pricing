"""CSV input loading. This is the only module (with cli.py) that touches files.

bonds.csv     one term sheet per row
              required: id, face_value, coupon_rate, frequency, issue_date,
                        maturity_date, day_count
              optional: business_day_convention (Following), calendar
                        (WeekendsOnly), redemption (100), eom (true),
                        first_coupon, penultimate_coupon
holidays.csv  calendar, date[, name]  - holidays per named calendar
market.csv    bond_id, settlement_date, quote_type, quote[, curve]
              quote_type: "yield", "clean_price", or "curve" (quote is then a
              z-spread over the named curve: 0.0045, 0.45% or 45bp)
curves.csv    curve, reference_date, tenor_years, zero_rate
              continuously compounded zero rates, ACT/365F pillar times

Headers are matched case-insensitively. Day counts and business-day rules
accept common aliases (see daycount.parse_day_count). Rates may be decimals
(0.0725) or percentages with a sign (7.25%); a bare number above 1 is
rejected as a likely percent/decimal mix-up rather than read as 725%.
Frequency may be a number (1, 2, 4, 12) or a word (annual, semi-annual,
quarterly, monthly). Dates are ISO (YYYY-MM-DD), which is unambiguous.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .calendars import HolidayCalendar
from .curve import CurveError, ZeroCurve
from .instrument import FixedRateBond, TermSheetError

BOND_REQUIRED = ("id", "face_value", "coupon_rate", "frequency", "issue_date", "maturity_date", "day_count")
BOND_OPTIONAL = {
    "business_day_convention": "Following",
    "calendar": "WeekendsOnly",
    "redemption": "100",
    "eom": "true",
    "first_coupon": "",
    "penultimate_coupon": "",
}
BOND_COLUMNS = BOND_REQUIRED + tuple(BOND_OPTIONAL)
MARKET_COLUMNS = ("bond_id", "settlement_date", "quote_type", "quote")
QUOTE_TYPES = ("yield", "clean_price", "curve")

_FREQ_WORDS = {
    "annual": 1, "annually": 1, "yearly": 1,
    "semiannual": 2, "semiannually": 2, "halfyearly": 2,
    "quarterly": 4,
    "monthly": 12,
}


class InputError(ValueError):
    """A problem in an input file, with the file and row it came from."""


@dataclass(frozen=True)
class Quote:
    bond_id: str
    settlement: date
    quote_type: str
    value: float
    row: int
    curve: str = ""


def _parse_date(text: str, where: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError as exc:
        raise InputError(f"{where}: invalid date {text!r} (expected YYYY-MM-DD)") from exc


def _optional_date(text: str, where: str) -> date | None:
    return _parse_date(text, where) if text and text.strip() else None


def _parse_bool(text: str, where: str) -> bool:
    t = text.strip().lower()
    if t in ("true", "yes", "1", "y"):
        return True
    if t in ("false", "no", "0", "n"):
        return False
    raise InputError(f"{where}: invalid boolean {text!r}")


def _parse_number(text: str, name: str, where: str) -> Decimal:
    try:
        d = Decimal(text.strip().replace(",", ""))
    except InvalidOperation as exc:
        raise InputError(f"{where}: {name} is not a number: {text!r}") from exc
    if not d.is_finite():
        raise InputError(f"{where}: {name} must be finite, got {text!r}")
    return d


def parse_rate(text: str, name: str, where: str) -> Decimal:
    """'0.0725' or '7.25%' -> Decimal('0.0725'). A bare value above 1 is rejected."""
    t = text.strip()
    if t.endswith("%"):
        return _parse_number(t[:-1], name, where) / Decimal(100)
    d = _parse_number(t, name, where)
    if abs(d) > 1:
        raise InputError(
            f"{where}: {name} {t} looks like a percentage; write it as a decimal "
            f"({d / 100}) or with a percent sign ({t}%)"
        )
    return d


def parse_spread(text: str, where: str) -> Decimal:
    """z-spread: '45bp' -> 0.0045, '0.45%' -> 0.0045, '0.0045' -> 0.0045."""
    t = text.strip().lower()
    if t.endswith("bp") or t.endswith("bps"):
        return _parse_number(t.rstrip("s")[:-2], "z-spread", where) / Decimal(10000)
    return parse_rate(text, "z-spread", where)


def parse_frequency(text: str, where: str) -> int:
    t = "".join(ch for ch in text.strip().lower() if ch not in " -_")
    if t in _FREQ_WORDS:
        return _FREQ_WORDS[t]
    try:
        return int(t)
    except ValueError as exc:
        raise InputError(
            f"{where}: frequency must be 1, 2, 4, 12 or annual/semi-annual/quarterly/monthly, got {text!r}"
        ) from exc


def _rows(path: Path, required: tuple[str, ...], optional: dict[str, str] | None = None):
    """Yield (line number, row) with lower-cased headers and defaults filled in."""
    optional = optional or {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        try:
            header = [h.strip().lower() for h in next(reader)]
        except StopIteration:
            raise InputError(f"{path}: file is empty") from None
        missing = [c for c in required if c not in header]
        if missing:
            raise InputError(f"{path}: missing columns {missing}")
        for line, values in enumerate(reader, start=2):  # header is line 1
            if not any(v.strip() for v in values):
                continue  # blank line
            row = dict(zip(header, values))
            for col, default in optional.items():
                if not (row.get(col) or "").strip():
                    row[col] = default
            yield line, row


def load_holidays(path: Path | None) -> dict[str, HolidayCalendar]:
    by_name: dict[str, set[date]] = defaultdict(set)
    if path is not None:
        for line, row in _rows(Path(path), ("calendar", "date")):
            by_name[row["calendar"].strip()].add(_parse_date(row["date"], f"{path}:{line}"))
    return {name: HolidayCalendar.from_dates(name, days) for name, days in by_name.items()}


def load_bonds(path: Path, calendars: dict[str, HolidayCalendar]) -> dict[str, FixedRateBond]:
    bonds: dict[str, FixedRateBond] = {}
    for line, row in _rows(Path(path), BOND_REQUIRED, BOND_OPTIONAL):
        where = f"{path}:{line}"
        bond_id = row["id"].strip()
        if not bond_id:
            raise InputError(f"{where}: empty id")
        if bond_id in bonds:
            raise InputError(f"{where}: duplicate bond id {bond_id!r}")
        cal_name = row["calendar"].strip()
        cal = calendars.get(cal_name)
        if cal is None:
            if cal_name != "WeekendsOnly":
                raise InputError(f"{where}: calendar {cal_name!r} has no entries in the holiday file")
            cal = HolidayCalendar()
        try:
            bonds[bond_id] = FixedRateBond(
                identifier=bond_id,
                face_value=_parse_number(row["face_value"], "face_value", where),
                coupon_rate=parse_rate(row["coupon_rate"], "coupon_rate", where),
                frequency=parse_frequency(row["frequency"], where),
                issue_date=_parse_date(row["issue_date"], where),
                maturity_date=_parse_date(row["maturity_date"], where),
                day_count=row["day_count"].strip(),
                business_day_convention=row["business_day_convention"].strip(),
                calendar=cal,
                redemption=_parse_number(row["redemption"], "redemption", where),
                eom=_parse_bool(row["eom"], where),
                first_coupon=_optional_date(row["first_coupon"], where),
                penultimate_coupon=_optional_date(row["penultimate_coupon"], where),
            )
        except TermSheetError as exc:
            raise InputError(f"{where}: bond {bond_id!r}: {exc}") from exc
    return bonds


def load_market(path: Path) -> list[Quote]:
    quotes = []
    for line, row in _rows(Path(path), MARKET_COLUMNS, {"curve": ""}):
        where = f"{path}:{line}"
        qt = row["quote_type"].strip().lower().replace(" ", "_")
        if qt not in QUOTE_TYPES:
            raise InputError(f"{where}: quote_type must be one of {QUOTE_TYPES}, got {qt!r}")
        curve = row["curve"].strip()
        if qt == "yield":
            value = parse_rate(row["quote"], "yield", where)
        elif qt == "curve":
            if not curve:
                raise InputError(f"{where}: quote_type 'curve' needs a curve name in the curve column")
            value = parse_spread(row["quote"], where)
        else:
            value = _parse_number(row["quote"], "clean price", where)
        quotes.append(Quote(row["bond_id"].strip(), _parse_date(row["settlement_date"], where), qt, float(value),
                            line, curve))
    return quotes


def load_curves(path: Path | None) -> dict[str, ZeroCurve]:
    pillars: dict[str, list] = defaultdict(list)
    refs: dict[str, date] = {}
    if path is None:
        return {}
    for line, row in _rows(Path(path), ("curve", "reference_date", "tenor_years", "zero_rate")):
        where = f"{path}:{line}"
        name = row["curve"].strip()
        ref = _parse_date(row["reference_date"], where)
        if refs.setdefault(name, ref) != ref:
            raise InputError(f"{where}: curve {name!r} has more than one reference_date")
        tenor = _parse_number(row["tenor_years"], "tenor_years", where)
        pillars[name].append((float(tenor), float(parse_rate(row["zero_rate"], "zero_rate", where))))
    curves = {}
    for name, pts in pillars.items():
        try:
            curves[name] = ZeroCurve.from_pillars(name, refs[name], pts)
        except CurveError as exc:
            raise InputError(f"{path}: {exc}") from exc
    return curves

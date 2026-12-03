"""CSV input loading. This is the only module (with cli.py) that touches files.

bonds.csv     one term sheet per row (columns in BOND_COLUMNS)
holidays.csv  calendar,date[,name]   - holidays per named calendar
market.csv    bond_id,settlement_date,quote_type,quote
              quote_type is "yield" (decimal, 0.0725 = 7.25%) or "clean_price" (per 100 face)
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .calendars import HolidayCalendar
from .instrument import FixedRateBond, TermSheetError

BOND_COLUMNS = (
    "id", "face_value", "coupon_rate", "frequency", "issue_date", "maturity_date",
    "day_count", "business_day_convention", "calendar", "redemption", "eom",
    "first_coupon", "penultimate_coupon",
)
MARKET_COLUMNS = ("bond_id", "settlement_date", "quote_type", "quote")
QUOTE_TYPES = ("yield", "clean_price")


class InputError(ValueError):
    """A problem in an input file, with the file and row it came from."""


@dataclass(frozen=True)
class Quote:
    bond_id: str
    settlement: date
    quote_type: str
    value: float
    row: int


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


def _rows(path: Path, required: tuple[str, ...]):
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise InputError(f"{path}: missing columns {missing}")
        for i, row in enumerate(reader, start=2):  # header is line 1
            yield i, row


def load_holidays(path: Path | None) -> dict[str, HolidayCalendar]:
    by_name: dict[str, set[date]] = defaultdict(set)
    if path is not None:
        for line, row in _rows(Path(path), ("calendar", "date")):
            by_name[row["calendar"].strip()].add(_parse_date(row["date"], f"{path}:{line}"))
    return {name: HolidayCalendar.from_dates(name, days) for name, days in by_name.items()}


def load_bonds(path: Path, calendars: dict[str, HolidayCalendar]) -> dict[str, FixedRateBond]:
    bonds: dict[str, FixedRateBond] = {}
    for line, row in _rows(Path(path), BOND_COLUMNS):
        where = f"{path}:{line}"
        bond_id = row["id"].strip()
        if not bond_id:
            raise InputError(f"{where}: empty id")
        if bond_id in bonds:
            raise InputError(f"{where}: duplicate bond id {bond_id!r}")
        cal_name = row["calendar"].strip() or "WeekendsOnly"
        cal = calendars.get(cal_name)
        if cal is None:
            if cal_name != "WeekendsOnly":
                raise InputError(f"{where}: calendar {cal_name!r} has no entries in the holiday file")
            cal = HolidayCalendar()
        try:
            freq = int(row["frequency"])
        except ValueError as exc:
            raise InputError(f"{where}: frequency must be an integer, got {row['frequency']!r}") from exc
        try:
            bonds[bond_id] = FixedRateBond(
                identifier=bond_id,
                face_value=row["face_value"].strip(),
                coupon_rate=row["coupon_rate"].strip(),
                frequency=freq,
                issue_date=_parse_date(row["issue_date"], where),
                maturity_date=_parse_date(row["maturity_date"], where),
                day_count=row["day_count"].strip(),
                business_day_convention=row["business_day_convention"].strip(),
                calendar=cal,
                redemption=(row["redemption"] or "100").strip(),
                eom=_parse_bool(row["eom"] or "true", where),
                first_coupon=_optional_date(row["first_coupon"], where),
                penultimate_coupon=_optional_date(row["penultimate_coupon"], where),
            )
        except TermSheetError as exc:
            raise InputError(f"{where}: bond {bond_id!r}: {exc}") from exc
    return bonds


def load_market(path: Path) -> list[Quote]:
    quotes = []
    for line, row in _rows(Path(path), MARKET_COLUMNS):
        where = f"{path}:{line}"
        qt = row["quote_type"].strip().lower()
        if qt not in QUOTE_TYPES:
            raise InputError(f"{where}: quote_type must be one of {QUOTE_TYPES}, got {qt!r}")
        try:
            value = float(Decimal(row["quote"].strip()))
        except Exception as exc:
            raise InputError(f"{where}: quote is not a number: {row['quote']!r}") from exc
        quotes.append(Quote(row["bond_id"].strip(), _parse_date(row["settlement_date"], where), qt, value, line))
    return quotes

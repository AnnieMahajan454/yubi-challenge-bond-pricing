"""Input generalisation: aliases, flexible CSV layout, and rejection of ambiguous input."""

from datetime import date
from decimal import Decimal

import pytest

from bondpricer.calendars import BusinessDayConvention as BDC
from bondpricer.calendars import parse_business_day_convention
from bondpricer.daycount import DayCount, parse_day_count
from bondpricer.engine import value_quote
from bondpricer.inputs import InputError, load_bonds, load_holidays, load_market, parse_frequency, parse_rate


@pytest.mark.parametrize(
    "name, expected",
    [
        ("ACT/360", DayCount.ACT_360), ("Actual/360", DayCount.ACT_360), ("a/360", DayCount.ACT_360),
        ("ACT/365F", DayCount.ACT_365F), ("Actual/365 (Fixed)", DayCount.ACT_365F), ("A/365F", DayCount.ACT_365F),
        ("30/360 US", DayCount.THIRTY_360_US), ("30U/360", DayCount.THIRTY_360_US), ("30/360 (SIFMA)", DayCount.THIRTY_360_US),
        ("30/360 BB", DayCount.THIRTY_360_BB), ("Bond Basis", DayCount.THIRTY_360_BB), ("30/360 ISDA", DayCount.THIRTY_360_BB),
        ("ACT/ACT ICMA", DayCount.ACT_ACT_ICMA), ("Actual/Actual (ICMA)", DayCount.ACT_ACT_ICMA), ("act/act isma", DayCount.ACT_ACT_ICMA),
    ],
)
def test_day_count_aliases(name, expected):
    assert parse_day_count(name) is expected


@pytest.mark.parametrize("name", ["30/360", "360/360", "ACT/365", "Actual/365", "ACT/ACT", "Actual/Actual"])
def test_ambiguous_day_counts_are_rejected(name):
    with pytest.raises(ValueError, match="ambiguous"):
        parse_day_count(name)


def test_unsupported_day_count_lists_choices():
    with pytest.raises(ValueError, match="expected one of ACT/360"):
        parse_day_count("ACT/ACT ISDA")


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Following", BDC.FOLLOWING), ("F", BDC.FOLLOWING),
        ("Modified Following", BDC.MODIFIED_FOLLOWING), ("modified_following", BDC.MODIFIED_FOLLOWING), ("MF", BDC.MODIFIED_FOLLOWING),
        ("Preceding", BDC.PRECEDING), ("Mod-Preceding", BDC.MODIFIED_PRECEDING), ("none", BDC.UNADJUSTED),
    ],
)
def test_business_day_convention_aliases(name, expected):
    assert parse_business_day_convention(name) is expected


@pytest.mark.parametrize("text, expected", [("0.0725", "0.0725"), ("7.25%", "0.0725"), (" 7.25 % ".replace(" %", "%"), "0.0725"), ("-0.5%", "-0.005")])
def test_rates(text, expected):
    assert parse_rate(text, "rate", "here") == Decimal(expected)


def test_bare_percentage_is_rejected_not_misread():
    # "7.25" would be 725% as a decimal. It is rejected with a hint instead.
    with pytest.raises(InputError, match="looks like a percentage"):
        parse_rate("7.25", "coupon_rate", "here")


@pytest.mark.parametrize("text, expected", [("2", 2), ("Semi-Annual", 2), ("semiannual", 2), ("Annual", 1), ("quarterly", 4), ("MONTHLY", 12)])
def test_frequency_words(text, expected):
    assert parse_frequency(text, "here") == expected


CANONICAL = (
    "id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count,business_day_convention,calendar,redemption,eom,first_coupon,penultimate_coupon\n"
    "A,1000000,0.0725,2,2024-01-15,2034-01-15,30/360 US,Following,H,100,true,,\n"
    "B,500000,0.055,4,2025-02-10,2030-05-15,ACT/360,ModifiedFollowing,WeekendsOnly,100,false,,\n"
)
# Same bonds: different column order, upper-case headers, a BOM, optional columns
# left out or blank, aliases, percentages and frequency words, and a blank line.
MESSY = (
    "﻿ID,Day_Count,Coupon_Rate,Frequency,Face_Value,Issue_Date,Maturity_Date,Calendar,EOM,Business_Day_Convention\n"
    "A,30U/360,7.25%,semi-annual,\"1,000,000\",2024-01-15,2034-01-15,H,,\n"
    "\n"
    "B,Actual/360,5.5%,Quarterly,500000,2025-02-10,2030-05-15,,no,Modified Following\n"
)
HOLIDAYS = "calendar,date,name\nH,2024-07-15,test\n"


def test_messy_file_prices_identically_to_canonical(tmp_path):
    for name, text in (("c.csv", CANONICAL), ("m.csv", MESSY), ("h.csv", HOLIDAYS)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    cals = load_holidays(tmp_path / "h.csv")
    clean = load_bonds(tmp_path / "c.csv", cals)
    messy = load_bonds(tmp_path / "m.csv", cals)
    assert clean.keys() == messy.keys()
    for k in clean:
        # Term sheets are equal field by field (calendar, defaults and all).
        assert clean[k] == messy[k]
        a = value_quote(clean[k], date(2026, 6, 15), "yield", 0.07)
        b = value_quote(messy[k], date(2026, 6, 15), "yield", 0.07)
        assert a == b


def test_market_file_accepts_percent_yield_and_header_case(tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("Bond_ID,Settlement_Date,Quote_Type,Quote\nA,2026-06-15,Yield,7.02%\nA,2026-06-15,Clean Price,101.375\n", encoding="utf-8")
    q = load_market(p)
    assert q[0].quote_type == "yield" and q[0].value == pytest.approx(0.0702, abs=1e-15)
    assert q[1].quote_type == "clean_price" and q[1].value == 101.375


def test_empty_file_is_an_input_error(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("", encoding="utf-8")
    with pytest.raises(InputError, match="empty"):
        load_bonds(p, {})

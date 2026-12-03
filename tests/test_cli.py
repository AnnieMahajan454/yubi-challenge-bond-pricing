"""CLI and input-file tests, sample-data cross-check and determinism."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from bondpricer.cli import main
from bondpricer.engine import value_quote
from bondpricer.inputs import InputError, load_bonds, load_curves, load_holidays, load_market, parse_spread
from qlref import QLBond, stub_reference_differs

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample"
ARGS = ["--bonds", str(SAMPLE / "bonds.csv"), "--market", str(SAMPLE / "market.csv"),
        "--holidays", str(SAMPLE / "holidays.csv"), "--curves", str(SAMPLE / "curves.csv")]

HEADER = ("id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count,"
          "business_day_convention,calendar,redemption,eom,first_coupon,penultimate_coupon\n")
GOOD = "X1,1000,0.05,2,2024-01-15,2029-01-15,30/360 US,Following,,100,true,,\n"


def run(argv, capsys):
    code = main(argv)
    out = capsys.readouterr()
    return code, out.out, out.err


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_sample_run_succeeds(capsys):
    code, out, err = run(["price", *ARGS, "--format", "json"], capsys)
    assert code == 0, err
    rows = json.loads(out)
    assert len(rows) == len(load_market(SAMPLE / "market.csv"))
    assert all(r["error"] == "" for r in rows)


def test_sample_quotes_match_quantlib():
    """Every sample quote, re-priced independently with QuantLib."""
    bonds = load_bonds(SAMPLE / "bonds.csv", load_holidays(SAMPLE / "holidays.csv"))
    curves = load_curves(SAMPLE / "curves.csv")
    for q in load_market(SAMPLE / "market.csv"):
        b = bonds[q.bond_id]
        assert not stub_reference_differs(b)
        # Curve rows: the price comes off the curve (checked against QuantLib in
        # test_curve); here the implied yield and risk are checked like any other row.
        v = value_quote(b, q.settlement, q.quote_type, q.value, curve=curves.get(q.curve))
        ref = QLBond(b)
        assert v.dirty_price == pytest.approx(ref.dirty_price(q.settlement, v.ytm), abs=1e-9)
        assert v.accrued_per_100 == pytest.approx(ref.accrued_per_100(q.settlement), abs=1e-10)
        if q.quote_type == "clean_price":
            assert v.ytm == pytest.approx(ref.ytm(q.settlement, q.value), abs=1e-9)
        assert v.modified_duration == pytest.approx(ref.modified(q.settlement, v.ytm), rel=1e-10)
        assert v.convexity == pytest.approx(ref.convexity(q.settlement, v.ytm), rel=1e-10)


def test_same_input_same_output_in_process(capsys):
    _, first, _ = run(["price", *ARGS, "--format", "csv"], capsys)
    _, second, _ = run(["price", *ARGS, "--format", "csv"], capsys)
    assert first == second


def test_same_input_same_output_across_processes():
    cmd = [sys.executable, "-m", "bondpricer", "price", *ARGS, "--format", "csv"]
    a = subprocess.run(cmd, capture_output=True, check=True).stdout
    b = subprocess.run(cmd, capture_output=True, check=True).stdout
    assert a == b and len(a) > 0


def test_cashflows_command(capsys):
    code, out, _ = run(["cashflows", "--bonds", str(SAMPLE / "bonds.csv"), "--holidays",
                        str(SAMPLE / "holidays.csv"), "--id", "SYN-B12"], capsys)
    assert code == 0
    lines = out.strip().splitlines()
    # 2024-12-20 -> 2027-03-20 quarterly = 9 coupons + redemption, plus header.
    assert len(lines) == 11
    # 2027-03-20 is a Saturday and Monday 2027-03-22 is a SYNTH holiday -> paid Tuesday.
    assert lines[-1].startswith("2026-12-20,2027-03-20,2027-03-23,redemption,750000.")
    # Quarterly ICMA coupon: 750000 * 0.069 / 4 = 12937.5
    assert lines[1].endswith(",coupon,12937.5000000000")


# ---------------------------------------------------------------- bad input files -> exit 2


@pytest.mark.parametrize(
    "row, msg",
    [
        ("X1,1000,0.05,2,2023-02-30,2029-01-15,30/360 US,Following,,100,true,,\n", "invalid date '2023-02-30'"),
        ("X1,1000,0.05,2,2024-01-15,2020-01-15,30/360 US,Following,,100,true,,\n", "must be after issue_date"),
        ("X1,0,0.05,2,2024-01-15,2029-01-15,30/360 US,Following,,100,true,,\n", "face_value must be positive"),
        ("X1,-500,0.05,2,2024-01-15,2029-01-15,30/360 US,Following,,100,true,,\n", "face_value must be positive"),
        ("X1,1000,0.05,two,2024-01-15,2029-01-15,30/360 US,Following,,100,true,,\n", "frequency must be 1, 2, 4, 12"),
        ("X1,1000,0.05,2,2024-01-15,2029-01-15,30/360 US,Following,NOPE,100,true,,\n", "calendar 'NOPE'"),
        ("X1,1000,0.05,2,2024-01-15,2029-01-15,30/360 US,Following,,100,maybe,,\n", "invalid boolean"),
        (GOOD + GOOD, "duplicate bond id"),
    ],
)
def test_bad_bond_file_exits_2(tmp_path, capsys, row, msg):
    bonds = write(tmp_path, "b.csv", HEADER + row)
    market = write(tmp_path, "m.csv", "bond_id,settlement_date,quote_type,quote\nX1,2025-01-01,yield,0.05\n")
    code, out, err = run(["price", "--bonds", bonds, "--market", market], capsys)
    assert code == 2
    assert msg in err
    assert out == ""


def test_missing_columns_exit_2(tmp_path, capsys):
    bonds = write(tmp_path, "b.csv", "id,face_value\nX1,1000\n")
    market = write(tmp_path, "m.csv", "bond_id,settlement_date,quote_type,quote\n")
    code, _, err = run(["price", "--bonds", bonds, "--market", market], capsys)
    assert code == 2 and "missing columns" in err


def test_missing_file_exit_2(capsys):
    code, _, err = run(["price", "--bonds", "no/such/file.csv", "--market", "x.csv"], capsys)
    assert code == 2 and err.startswith("error:")


@pytest.mark.parametrize(
    "market_row, msg",
    [
        ("X1,2025-01-01,spread,0.01", "quote_type must be one of"),
        ("X1,2025-01-01,yield,abc", "yield is not a number"),
        ("X1,2025-13-01,yield,0.05", "invalid date"),
    ],
)
def test_bad_market_file_exits_2(tmp_path, capsys, market_row, msg):
    bonds = write(tmp_path, "b.csv", HEADER + GOOD)
    market = write(tmp_path, "m.csv", f"bond_id,settlement_date,quote_type,quote\n{market_row}\n")
    code, _, err = run(["price", "--bonds", bonds, "--market", market], capsys)
    assert code == 2 and msg in err


# ---------------------------------------------------------------- row failures -> exit 1, no number


@pytest.mark.parametrize(
    "market_row, error_type, extra",
    [
        ("X1,2030-01-01,yield,0.05", "PricingError", []),  # settlement after maturity
        ("X1,2029-01-15,yield,0.05", "PricingError", []),  # settlement on maturity
        ("X1,2023-01-01,yield,0.05", "PricingError", []),  # before issue
        ("NOPE,2025-01-01,yield,0.05", "PricingError", []),  # unknown bond
        ("X1,2025-01-01,clean_price,-3", "PricingError", []),
        ("X1,2025-01-01,clean_price,97.5", "YieldSolveError", ["--max-iter", "1"]),  # non-convergent
    ],
)
def test_row_failure_reports_error_and_no_numbers(tmp_path, capsys, market_row, error_type, extra):
    bonds = write(tmp_path, "b.csv", HEADER + GOOD)
    market = write(tmp_path, "m.csv",
                   f"bond_id,settlement_date,quote_type,quote\n{market_row}\nX1,2025-01-01,yield,0.05\n")
    code, out, err = run(["price", "--bonds", bonds, "--market", market, "--format", "json", *extra], capsys)
    assert code == 1
    bad, good = json.loads(out)
    assert bad["error"].startswith(error_type)
    assert bad["clean_price"] == bad["ytm"] == bad["dirty_price"] == ""
    assert good["error"] == "" and good["clean_price"] != ""
    assert "1 of 2 quotes failed" in err


def test_input_error_is_value_error():
    assert issubclass(InputError, ValueError)


# ---------------------------------------------------------------- zero curves


CURVES = "curve,reference_date,tenor_years,zero_rate\nC1,2026-06-15,0,5%\nC1,2026-06-15,10,6%\n"
BONDS_ONE = HEADER + GOOD


@pytest.mark.parametrize("text,expected", [("45bp", "0.0045"), ("45 bps", "0.0045"), ("0.45%", "0.0045"),
                                           ("0.0045", "0.0045"), ("-10bp", "-0.001")])
def test_parse_spread(text, expected):
    from decimal import Decimal
    assert parse_spread(text, "x") == Decimal(expected)


def test_curve_quote_prices(tmp_path, capsys):
    market = "bond_id,settlement_date,quote_type,quote,curve\nX1,2026-06-15,curve,25bp,C1\n"
    code, out, err = run(["price", "--bonds", write(tmp_path, "b.csv", BONDS_ONE), "--market",
                          write(tmp_path, "m.csv", market), "--curves", write(tmp_path, "c.csv", CURVES),
                          "--format", "json"], capsys)
    assert code == 0, err
    row = json.loads(out)[0]
    assert row["error"] == "" and row["quote_type"] == "curve"


@pytest.mark.parametrize("market,curves,message", [
    ("bond_id,settlement_date,quote_type,quote,curve\nX1,2026-06-15,curve,25bp,\n", CURVES, "needs a curve name"),
    ("bond_id,settlement_date,quote_type,quote,curve\nX1,2026-06-15,curve,25bp,NOPE\n", CURVES, "not in the curves"),
    ("bond_id,settlement_date,quote_type,quote,curve\nX1,2026-06-15,curve,25bp,C1\n",
     "curve,reference_date,tenor_years,zero_rate\nC1,2026-06-15,1,5%\nC1,2026-07-15,2,5%\n",
     "more than one reference_date"),
    ("bond_id,settlement_date,quote_type,quote,curve\nX1,2026-06-15,curve,25bp,C1\n",
     "curve,reference_date,tenor_years,zero_rate\nC1,2026-06-15,1,5%\nC1,2026-06-15,1,6%\n",
     "strictly increasing"),
])
def test_bad_curve_inputs_are_rejected(tmp_path, capsys, market, curves, message):
    code, _, err = run(["price", "--bonds", write(tmp_path, "b.csv", BONDS_ONE), "--market",
                        write(tmp_path, "m.csv", market), "--curves", write(tmp_path, "c.csv", curves)], capsys)
    assert code == 2 and message in err

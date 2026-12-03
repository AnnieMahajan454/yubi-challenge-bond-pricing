"""Hostile inputs through the real command line.

Two promises, checked on randomly generated files:

1. Whatever the files contain, the CLI exits with 0, 1 or 2 and never shows a
   Python traceback. Garbage in a file is exit 2 with a message naming the file.
2. When the files are well-formed but the numbers are extreme (yields near
   -100%, prices of 1e-9 or 1e9, settlement a day before maturity, 50-year
   monthly bonds, a spread of -50%), every row is either priced with finite,
   self-consistent numbers or carries an error message and no numbers.
"""

import contextlib
import csv
import io
import math
import tempfile
from datetime import date, timedelta
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from bondpricer.cli import main

BOND_HEADER = ("id,face_value,coupon_rate,frequency,issue_date,maturity_date,day_count,"
               "business_day_convention,calendar,redemption,eom,first_coupon,penultimate_coupon")
MARKET_HEADER = "bond_id,settlement_date,quote_type,quote,curve"
CURVES = "curve,reference_date,tenor_years,zero_rate\nC,1990-01-01,0,5%\nC,1990-01-01,100,6%\n"
NUMBERS = ("clean_price", "dirty_price", "accrued_per_100", "ytm", "macaulay_duration",
           "modified_duration", "convexity", "dv01_per_100")


def run_cli(bonds: str, market: str, curves: str = CURVES, workers: str = "1"):
    with tempfile.TemporaryDirectory() as d:
        paths = {}
        for name, text in (("b", bonds), ("m", market), ("c", curves)):
            paths[name] = Path(d) / f"{name}.csv"
            paths[name].write_text(text, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["price", "--bonds", str(paths["b"]), "--market", str(paths["m"]),
                         "--curves", str(paths["c"]), "--format", "csv", "--workers", workers])
    return code, out.getvalue(), err.getvalue()


@st.composite
def bond_row(draw, i):
    issue = draw(st.dates(min_value=date(1990, 1, 1), max_value=date(2040, 12, 31)))
    maturity = issue + timedelta(days=draw(st.integers(2, 365 * 50)))
    face = draw(st.sampled_from(["100", "1000000", "0.01", "1e12"]))
    rate = draw(st.sampled_from(["0", "0.0001", "5%", "0.25", "1"]))
    freq = draw(st.sampled_from(["1", "2", "4", "12", "annual", "Semi-Annual", "monthly"]))
    dc = draw(st.sampled_from(["ACT/360", "ACT/365F", "30/360 US", "30/360 BB", "ACT/ACT ICMA",
                               "Actual/365 (Fixed)", "30U/360", "Bond Basis"]))
    bdc = draw(st.sampled_from(["Following", "MF", "None", "Preceding", "Modified Preceding"]))
    redemption = draw(st.sampled_from(["100", "1", "150"]))
    eom = draw(st.sampled_from(["true", "false"]))
    row = f"B{i},{face},{rate},{freq},{issue},{maturity},{dc},{bdc},,{redemption},{eom},,"
    return row, issue, maturity


@st.composite
def book(draw):
    bonds = [draw(bond_row(i)) for i in range(draw(st.integers(1, 4)))]
    quotes = []
    for _ in range(draw(st.integers(1, 8))):
        k = draw(st.integers(0, len(bonds) - 1))
        _, issue, maturity = bonds[k]
        life = (maturity - issue).days
        settle = issue + timedelta(days=draw(st.one_of(st.integers(0, life - 1),
                                                       st.sampled_from([life - 1, life - 2, 0]))))
        settle = max(issue, min(settle, maturity - timedelta(days=1)))
        qt = draw(st.sampled_from(["yield", "clean_price", "curve"]))
        value = draw(st.sampled_from({
            "yield": ["0.05", "-0.5", "-0.99", "0", "1e-12", "0.3", "1", "-90%", "0.999"],
            "clean_price": ["50", "1e9", "0.0001", "200", "5000", "100", "1e-9", "99.99"],
            "curve": ["0", "45bp", "-0.3", "0.9", "-50%", "1"],
        }[qt]))
        quotes.append(f"B{k},{settle},{qt},{value},{'C' if qt == 'curve' else ''}")
    rows = [b[0] for b in bonds]
    return BOND_HEADER + "\n" + "\n".join(rows) + "\n", MARKET_HEADER + "\n" + "\n".join(quotes) + "\n"


@settings(max_examples=60, deadline=None)
@given(book(), st.sampled_from(["1", "2"]))
def test_extreme_but_valid_numbers_are_priced_or_refused_cleanly(files, workers):
    bonds, market = files
    code, out, err = run_cli(bonds, market, workers=workers)
    assert "Traceback" not in err
    assert code in (0, 1), err
    rows = list(csv.DictReader(io.StringIO(out)))
    assert len(rows) == market.count("\n") - 1
    assert (code == 0) == all(r["error"] == "" for r in rows)
    for r in rows:
        if r["error"]:
            assert all(r[k] == "" for k in NUMBERS), r
            continue
        v = {k: float(r[k]) for k in NUMBERS}
        assert all(math.isfinite(x) for x in v.values()), r
        # Output has 10 decimal places, so a price below 5e-11 prints as zero (a
        # 30-year zero coupon under a 90% spread is worth about 5e-11 per 100).
        assert v["dirty_price"] >= 0 and v["accrued_per_100"] >= 0
        assert math.isclose(v["dirty_price"], v["clean_price"] + v["accrued_per_100"],
                            rel_tol=1e-9, abs_tol=1e-9), r
        assert v["macaulay_duration"] >= 0 and v["convexity"] >= 0 and v["dv01_per_100"] >= 0


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(["bonds", "market", "curves"]),
       st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=300))
def test_garbage_files_are_rejected_without_a_traceback(which, junk):
    good_bond = "B0,100,0.05,2,2020-01-15,2030-01-15,ACT/ACT ICMA,Following,,100,true,,"
    files = {"bonds": BOND_HEADER + "\n" + good_bond + "\n",
             "market": MARKET_HEADER + "\nB0,2026-06-15,yield,0.05,\n",
             "curves": CURVES}
    files[which] = junk
    code, _, err = run_cli(files["bonds"], files["market"], files["curves"])
    assert "Traceback" not in err
    assert code in (0, 1, 2)
    if code == 2:
        assert err.startswith("error:")

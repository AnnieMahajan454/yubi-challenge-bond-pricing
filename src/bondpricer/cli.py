"""Command-line interface.

    bondpricer price --bonds data/sample/bonds.csv --market data/sample/market.csv \\
                     --holidays data/sample/holidays.csv [--format table|csv|json] [--output FILE]
    bondpricer cashflows --bonds data/sample/bonds.csv --holidays data/sample/holidays.csv --id BOND

    bondpricer price ... --workers 0          # one worker process per CPU

Exit status: 0 all rows priced, 1 some rows failed (reported per row), 2 bad input files.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from decimal import ROUND_HALF_EVEN, Decimal

from .batch import Job, Outcome, resolve_workers, value_many
from .engine import Valuation
from .inputs import InputError, load_bonds, load_curves, load_holidays, load_market
from .pricing import DEFAULT_MAX_ITER, DEFAULT_TOL, cash_flows

DP = 10  # decimal places in printed output
Q = Decimal(1).scaleb(-DP)

COLUMNS = (
    "bond_id", "settlement", "quote_type", "quote", "clean_price", "dirty_price",
    "accrued_per_100", "accrued_amount", "ytm", "macaulay_duration", "modified_duration",
    "convexity", "dv01_per_100", "dv01_amount", "next_payment_date", "error",
)


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.{DP}f}"
    if isinstance(v, Decimal):
        return str(v.quantize(Q, rounding=ROUND_HALF_EVEN))
    return str(v)


def _row(v: Valuation | None, quote, error: str = "") -> dict[str, str]:
    if v is None:
        base = {c: "" for c in COLUMNS}
        base.update(bond_id=quote.bond_id, settlement=str(quote.settlement), quote_type=quote.quote_type,
                    quote=_fmt(quote.value), error=error)
        return base
    out = {c: _fmt(getattr(v, c)) for c in COLUMNS if c != "error"}
    out["error"] = ""
    return out


def _render(rows: list[dict[str, str]], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(rows, indent=2) + "\n"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
    shown = ("bond_id", "settlement", "clean_price", "dirty_price", "accrued_per_100", "ytm",
             "modified_duration", "convexity", "dv01_per_100", "error")
    table = [list(shown)] + [[r[c] for c in shown] for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(shown))]
    lines = ["  ".join(cell.rjust(w) if i > 1 else cell.ljust(w) for i, (cell, w) in enumerate(zip(row, widths))).rstrip()
             for row in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines) + "\n"


def cmd_price(args) -> int:
    calendars = load_holidays(args.holidays)
    bonds = load_bonds(args.bonds, calendars)
    quotes = load_market(args.market)
    curves = load_curves(args.curves)
    for q in quotes:
        if q.curve and q.curve not in curves:
            raise InputError(f"{args.market}:{q.row}: curve {q.curve!r} is not in the curves file")
    known = [q for q in quotes if q.bond_id in bonds]
    jobs = [Job(bonds[q.bond_id], q.settlement, q.quote_type, q.value, curves.get(q.curve)) for q in known]
    outcomes = iter(value_many(jobs, args.workers, args.tol, args.max_iter))
    rows, failed = [], 0
    for q in quotes:
        if q.bond_id not in bonds:
            outcome = Outcome(None, f"PricingError: unknown bond id {q.bond_id!r}")
        else:
            outcome = next(outcomes)
        if outcome.valuation is None:
            failed += 1
        rows.append(_row(outcome.valuation, q, outcome.error))
    text = _render(rows, args.format)
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if failed:
        print(f"{failed} of {len(quotes)} quotes failed", file=sys.stderr)
    return 1 if failed else 0


def cmd_cashflows(args) -> int:
    bonds = load_bonds(args.bonds, load_holidays(args.holidays))
    bond = bonds.get(args.id)
    if bond is None:
        raise InputError(f"unknown bond id {args.id!r}")
    sys.stdout.write("accrual_start,accrual_end,payment_date,kind,amount\n")
    for c in cash_flows(bond):
        sys.stdout.write(f"{c.accrual_start},{c.accrual_end},{c.payment_date},{c.kind},{_fmt(c.amount)}\n")
    return 0


def _workers(text: str) -> int:
    try:
        return resolve_workers(int(text))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bondpricer", description="Fixed-rate bond pricing and risk")
    sub = p.add_subparsers(dest="command", required=True)

    pp = sub.add_parser("price", help="price every quote in a market file")
    pp.add_argument("--bonds", required=True, help="term sheets CSV")
    pp.add_argument("--market", required=True, help="quotes CSV (yield, clean_price or curve)")
    pp.add_argument("--holidays", help="holiday calendar CSV")
    pp.add_argument("--curves", help="zero curves CSV (for quote_type curve)")
    pp.add_argument("--format", choices=("table", "csv", "json"), default="table")
    pp.add_argument("--output", help="write to this file instead of stdout")
    pp.add_argument("--tol", type=float, default=DEFAULT_TOL, help=f"yield solver tolerance (default {DEFAULT_TOL})")
    pp.add_argument("--max-iter", type=int, default=DEFAULT_MAX_ITER,
                    help=f"yield solver iteration limit (default {DEFAULT_MAX_ITER})")
    pp.add_argument("--workers", type=_workers, default=1,
                    help="worker processes (default 1 = in-process; 0 = one per CPU). "
                         "Output is identical for any value.")
    pp.set_defaults(func=cmd_price)

    pc = sub.add_parser("cashflows", help="print the cash-flow schedule of one bond")
    pc.add_argument("--bonds", required=True)
    pc.add_argument("--holidays")
    pc.add_argument("--id", required=True)
    pc.set_defaults(func=cmd_cashflows)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (InputError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

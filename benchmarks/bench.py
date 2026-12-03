"""Throughput and latency benchmark for the pricing engine.

    python benchmarks/bench.py                       # 1k, 10k and 100k bonds
    python benchmarks/bench.py --sizes 10000 --out benchmarks/output

For each size N it generates N synthetic bonds (fixed seed, all five day
counts, all frequencies; maturities off the
roll grid give front stubs), then times, one call at a time:
  build   - FixedRateBond construction (validation + schedule generation)
  yield   - value_quote from a yield quote (price, accrued, risk)
  price   - value_quote from a clean-price quote (yield solve, accrued, risk)
Latencies are wall-clock per call (time.perf_counter_ns), single thread.
Results go to <out>/results.json and <out>/results.md together with the
Python version, platform and CPU model; a cProfile summary of the price
path goes to <out>/profile.txt.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import math
import platform
import pstats
import random
import statistics
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from bondpricer.engine import value_quote
from bondpricer.instrument import FixedRateBond
from bondpricer.pricing import clean_price

SETTLEMENT = date(2026, 6, 15)
DAY_COUNTS = ["ACT/360", "ACT/365F", "30/360 US", "30/360 BB", "ACT/ACT ICMA"]
SEED = 20261203


def cpu_model() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        if sys.platform.startswith("linux"):
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def make_term_sheets(n: int, seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    sheets = []
    for i in range(n):
        freq = rng.choice([1, 2, 2, 2, 4, 12])
        issue = date(2010, 1, 1) + timedelta(days=rng.randrange(0, (SETTLEMENT - date(2010, 1, 1)).days))
        years = rng.randint(1, 30)
        maturity = issue + timedelta(days=int(years * 365.25) + rng.randint(-40, 40))
        if maturity <= SETTLEMENT + timedelta(days=30):
            maturity = SETTLEMENT + timedelta(days=rng.randint(30, 3650))
        sheets.append(dict(
            identifier=f"BM{i:06d}",
            face_value=Decimal(rng.choice([100000, 500000, 1000000])),
            coupon_rate=Decimal(rng.randint(0, 1200)) / Decimal(10000),
            frequency=freq,
            issue_date=issue,
            maturity_date=maturity,
            day_count=rng.choice(DAY_COUNTS),
            eom=rng.random() < 0.5,
        ))
    return sheets


def pct(sorted_ns: list[int], p: float) -> float:
    """Nearest-rank percentile, in microseconds."""
    rank = math.ceil(p / 100 * len(sorted_ns))  # 1-based
    return sorted_ns[max(rank, 1) - 1] / 1000


def summarise(ns: list[int]) -> dict:
    s = sorted(ns)
    total_s = sum(ns) / 1e9
    return {
        "calls": len(ns),
        "total_s": round(total_s, 4),
        "throughput_per_s": round(len(ns) / total_s, 1),
        "mean_us": round(statistics.fmean(ns) / 1000, 2),
        "p50_us": round(pct(s, 50), 2),
        "p95_us": round(pct(s, 95), 2),
        "p99_us": round(pct(s, 99), 2),
        "max_us": round(s[-1] / 1000, 2),
    }


def run_size(n: int) -> dict:
    sheets = make_term_sheets(n)
    rng = random.Random(SEED + n)
    clock = time.perf_counter_ns

    build_ns, bonds = [], []
    for sh in sheets:
        t0 = clock()
        b = FixedRateBond(**sh)
        build_ns.append(clock() - t0)
        bonds.append(b)

    yields = [rng.uniform(0.01, 0.12) for _ in bonds]
    # Clean-price quotes from a different yield, so the solver has real work to do.
    prices = [clean_price(b, SETTLEMENT, y + rng.uniform(-0.01, 0.01)) for b, y in zip(bonds, yields)]

    for b, y in zip(bonds[:200], yields):  # warm-up
        value_quote(b, SETTLEMENT, "yield", y)

    yield_ns = []
    for b, y in zip(bonds, yields):
        t0 = clock()
        value_quote(b, SETTLEMENT, "yield", y)
        yield_ns.append(clock() - t0)

    price_ns = []
    for b, p in zip(bonds, prices):
        t0 = clock()
        value_quote(b, SETTLEMENT, "clean_price", p)
        price_ns.append(clock() - t0)

    return {
        "bonds": n,
        "build": summarise(build_ns),
        "yield_quote": summarise(yield_ns),
        "price_quote": summarise(price_ns),
    }


def profile_price_path(n: int = 2000) -> str:
    bonds = [FixedRateBond(**sh) for sh in make_term_sheets(n)]
    prices = [clean_price(b, SETTLEMENT, 0.07) for b in bonds]
    prof = cProfile.Profile()
    prof.enable()
    for b, p in zip(bonds, prices):
        value_quote(b, SETTLEMENT, "clean_price", p)
    prof.disable()
    buf = io.StringIO()
    pstats.Stats(prof, stream=buf).sort_stats("cumulative").print_stats(25)
    # Show repository-relative paths, not the local checkout location.
    root = str(Path(__file__).resolve().parents[1])
    return buf.getvalue().replace(root + "\\", "").replace(root + "/", "")


def environment() -> dict:
    return {
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "cpu": cpu_model(),
        "seed": SEED,
        "settlement": SETTLEMENT.isoformat(),
        "timer": "time.perf_counter_ns, one call per sample, single thread",
    }


def to_markdown(env: dict, results: list[dict]) -> str:
    lines = ["# Benchmark results", "", "Measured by `benchmarks/bench.py`. Synthetic bonds, fixed seed.", ""]
    lines += [f"- {k}: {v}" for k, v in env.items()]
    lines += ["", "| bonds | operation | calls | total s | per second | mean us | p50 us | p95 us | p99 us | max us |",
              "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in results:
        for op in ("build", "yield_quote", "price_quote"):
            s = r[op]
            lines.append(f"| {r['bonds']} | {op} | {s['calls']} | {s['total_s']} | {s['throughput_per_s']} | "
                         f"{s['mean_us']} | {s['p50_us']} | {s['p95_us']} | {s['p99_us']} | {s['max_us']} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 100000])
    ap.add_argument("--out", default=str(Path(__file__).parent / "output"))
    ap.add_argument("--no-profile", action="store_true")
    args = ap.parse_args()

    env = environment()
    results = []
    for n in args.sizes:
        r = run_size(n)
        results.append(r)
        print(f"N={n}: yield p50 {r['yield_quote']['p50_us']}us p99 {r['yield_quote']['p99_us']}us | "
              f"price p50 {r['price_quote']['p50_us']}us p99 {r['price_quote']['p99_us']}us", flush=True)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({"environment": env, "results": results}, indent=2) + "\n")
    (out / "results.md").write_text(to_markdown(env, results))
    if not args.no_profile:
        (out / "profile.txt").write_text(profile_price_path())
    print(f"wrote {out}")


if __name__ == "__main__":
    main()

"""Latency, throughput and scaling benchmark.

    python benchmarks/bench.py                         # full run, writes benchmarks/output/
    python benchmarks/bench.py --bonds 2000 --repeats 2 --out /tmp/x   # quick check
    python benchmarks/compare.py baseline.json current.json            # speedup table

Workload (synthetic, fixed seed): N bonds with a uniform mix of the five day
counts, frequency drawn from {1, 2, 2, 2, 4, 12}, issue dates 2010-2026,
tenors 1-30 years, coupons 0-12%, eom on or off. Settlement 2026-06-15. Bonds
whose maturity would fall before settlement are moved to 30 days-10 years after
it, so every quote is priceable. Yields are uniform in [1%, 12%]; clean-price
quotes come from a yield 0-100bp away, so the solver has real work to do.

Scenarios (each repeated R times on freshly built bond objects):
  cold_latency   first quote on each bond, single thread, one timed call per quote
                 (yield quote, then clean-price quote, each on a new bond object)
  warm_latency   a second quote on a bond that has already been priced
  sequential     plain loop of value_quote over N clean-price quotes, single thread
  batch_wK       batch.value_many over the same quotes with K worker processes,
                 pool start-up included in the time (only if bondpricer.batch exists)
  scale          throughput at N and 10N bonds with all workers, plus memory held
                 by the bond objects after pricing (tracemalloc), run once

Reported: p50/p95/p99 latency (nearest rank, pooled over repeats), throughput
mean, standard deviation and 95% confidence interval over the repeats
(Student t), and the environment. The same script runs against older code via
PYTHONPATH, which is how the baseline in benchmarks/output/ was produced.
"""

from __future__ import annotations

import argparse
import cProfile
import gc
import io
import json
import math
import os
import platform
import pstats
import random
import statistics
import subprocess
import sys
import time
import tracemalloc
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import bondpricer
from bondpricer.engine import value_quote
from bondpricer.instrument import FixedRateBond
from bondpricer.pricing import clean_price

try:
    from bondpricer.batch import Job, value_many
except ImportError:  # older code (the baseline) has no batch module
    Job = value_many = None

SETTLEMENT = date(2026, 6, 15)
DAY_COUNTS = ["ACT/360", "ACT/365F", "30/360 US", "30/360 BB", "ACT/ACT ICMA"]
SEED = 20261203
# Two-sided 95% Student t quantiles for n-1 degrees of freedom.
T95 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262}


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


def code_version() -> str:
    try:
        root = Path(bondpricer.__file__).resolve().parents[2]
        return subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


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


def make_quotes(sheets: list[dict]) -> tuple[list[float], list[float]]:
    rng = random.Random(SEED + 1)
    yields = [rng.uniform(0.01, 0.12) for _ in sheets]
    prices = [clean_price(FixedRateBond(**sh), SETTLEMENT, y + rng.uniform(-0.01, 0.01))
              for sh, y in zip(sheets, yields)]
    return yields, prices


def pct(sorted_ns: list[int], p: float) -> float:
    rank = math.ceil(p / 100 * len(sorted_ns))  # nearest rank, 1-based
    return round(sorted_ns[max(rank, 1) - 1] / 1000, 2)


def latency_summary(ns: list[int]) -> dict:
    s = sorted(ns)
    return {"calls": len(s), "p50_us": pct(s, 50), "p95_us": pct(s, 95), "p99_us": pct(s, 99),
            "mean_us": round(statistics.fmean(s) / 1000, 2)}


def rate_summary(rates: list[float]) -> dict:
    mean = statistics.fmean(rates)
    sd = statistics.stdev(rates) if len(rates) > 1 else 0.0
    half = T95.get(len(rates) - 1, 1.96) * sd / math.sqrt(len(rates)) if len(rates) > 1 else 0.0
    return {"repeats": len(rates), "mean_per_s": round(mean, 1), "sd_per_s": round(sd, 1),
            "ci95_low": round(mean - half, 1), "ci95_high": round(mean + half, 1),
            "runs_per_s": [round(r, 1) for r in rates]}


def timed_calls(bonds, quote_type, values) -> list[int]:
    clock = time.perf_counter_ns
    out = []
    for b, v in zip(bonds, values):
        t0 = clock()
        value_quote(b, SETTLEMENT, quote_type, v)
        out.append(clock() - t0)
    return out


def run(n: int, repeats: int, workers_list: list[int]) -> dict:
    sheets = make_term_sheets(n)
    yields, prices = make_quotes(sheets)
    res: dict = {"cold_yield": [], "cold_price": [], "warm_yield": [], "sequential": [],
                 **{f"batch_w{w}": [] for w in workers_list}}
    for r in range(repeats):
        gc.collect()
        bonds = [FixedRateBond(**sh) for sh in sheets]
        res["cold_yield"] += timed_calls(bonds, "yield", yields)
        res["warm_yield"] += timed_calls(bonds, "yield", [y + 0.0005 for y in yields])
        bonds = [FixedRateBond(**sh) for sh in sheets]
        res["cold_price"] += timed_calls(bonds, "clean_price", prices)

        bonds = [FixedRateBond(**sh) for sh in sheets]
        t0 = time.perf_counter()
        for b, p in zip(bonds, prices):
            value_quote(b, SETTLEMENT, "clean_price", p)
        res["sequential"].append(n / (time.perf_counter() - t0))

        if value_many is not None:
            for w in workers_list:
                jobs = [Job(FixedRateBond(**sh), SETTLEMENT, "clean_price", p) for sh, p in zip(sheets, prices)]
                t0 = time.perf_counter()
                value_many(jobs, workers=w)
                res[f"batch_w{w}"].append(n / (time.perf_counter() - t0))
        print(f"  repeat {r + 1}/{repeats}: sequential {res['sequential'][-1]:.0f}/s", flush=True)

    out = {"latency": {k: latency_summary(res[k]) for k in ("cold_yield", "cold_price", "warm_yield")},
           "throughput": {"sequential": rate_summary(res["sequential"])}}
    if value_many is not None:
        for w in workers_list:
            out["throughput"][f"batch_w{w}"] = rate_summary(res[f"batch_w{w}"])
    return out


def scale(sizes: list[int], workers: int) -> list[dict]:
    rows = []
    for n in sizes:
        sheets = make_term_sheets(n)
        _, prices = make_quotes(sheets)
        gc.collect()
        tracemalloc.start()
        bonds = [FixedRateBond(**sh) for sh in sheets]
        for b, p in zip(bonds[:2000], prices):  # fill some caches so their size is counted
            value_quote(b, SETTLEMENT, "clean_price", p)
        mem_built = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        del bonds
        gc.collect()
        jobs = [Job(FixedRateBond(**sh), SETTLEMENT, "clean_price", p) for sh, p in zip(sheets, prices)]
        t0 = time.perf_counter()
        value_many(jobs, workers=workers)
        secs = time.perf_counter() - t0
        rows.append({"bonds": n, "workers": workers, "seconds": round(secs, 2),
                     "per_s": round(n / secs, 1), "bond_objects_mb": round(mem_built / 2**20, 1)})
        print(f"  scale N={n}: {rows[-1]}", flush=True)
    return rows


def profile_price_path(n: int = 2000) -> str:
    sheets = make_term_sheets(n)
    _, prices = make_quotes(sheets)
    bonds = [FixedRateBond(**sh) for sh in sheets]
    prof = cProfile.Profile()
    prof.enable()
    for b, p in zip(bonds, prices):
        value_quote(b, SETTLEMENT, "clean_price", p)
    prof.disable()
    buf = io.StringIO()
    pstats.Stats(prof, stream=buf).sort_stats("cumulative").print_stats(20)
    root = str(Path(bondpricer.__file__).resolve().parents[2])
    return buf.getvalue().replace(root + "\\", "").replace(root + "/", "")


def environment(n: int, repeats: int) -> dict:
    return {
        "code_commit": code_version(),
        "python": sys.version.split()[0],
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "cpu": cpu_model(),
        "logical_cpus": os.cpu_count(),
        "bonds": n,
        "repeats": repeats,
        "seed": SEED,
        "settlement": SETTLEMENT.isoformat(),
        "timer": "time.perf_counter_ns; single-thread latencies are one call per sample",
    }


def to_markdown(data: dict) -> str:
    env = data["environment"]
    lines = ["# Benchmark results", "", "Produced by `benchmarks/bench.py`; workload described in its docstring.", ""]
    lines += [f"- {k}: {v}" for k, v in env.items()]
    lines += ["", "## Latency per quote (single thread, pooled over repeats)", "",
              "| scenario | calls | mean µs | p50 µs | p95 µs | p99 µs |", "|---|---:|---:|---:|---:|---:|"]
    for k, s in data["latency"].items():
        lines.append(f"| {k} | {s['calls']} | {s['mean_us']} | {s['p50_us']} | {s['p95_us']} | {s['p99_us']} |")
    lines += ["", "## Throughput, clean-price quotes (yield solve + risk)", "",
              "| mode | repeats | mean / s | sd | 95% CI |", "|---|---:|---:|---:|---|"]
    for k, s in data["throughput"].items():
        lines.append(f"| {k} | {s['repeats']} | {s['mean_per_s']} | {s['sd_per_s']} | {s['ci95_low']} – {s['ci95_high']} |")
    if data.get("scale"):
        lines += ["", "## Scale (run once, all workers)", "",
                  "| bonds | workers | seconds | quotes / s | bond objects MB |", "|---:|---:|---:|---:|---:|"]
        for r in data["scale"]:
            lines.append(f"| {r['bonds']} | {r['workers']} | {r['seconds']} | {r['per_s']} | {r['bond_objects_mb']} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bonds", type=int, default=20000)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, os.cpu_count() or 1])
    ap.add_argument("--scale", type=int, nargs="*", default=None,
                    help="bond counts for the scaling run (default: N and 10N); pass nothing to skip")
    ap.add_argument("--out", default=str(Path(__file__).parent / "output"))
    ap.add_argument("--name", default="results", help="output file stem")
    args = ap.parse_args()

    workers = sorted(set(args.workers))
    print(f"bondpricer from {Path(bondpricer.__file__).parent}", flush=True)
    data = {"environment": environment(args.bonds, args.repeats)}
    data.update(run(args.bonds, args.repeats, workers))
    sizes = [args.bonds, 10 * args.bonds] if args.scale is None else args.scale
    if value_many is not None and sizes:
        data["scale"] = scale(sizes, os.cpu_count() or 1)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{args.name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (out / f"{args.name}.md").write_text(to_markdown(data), encoding="utf-8")
    (out / f"{args.name}_profile.txt").write_text(profile_price_path(), encoding="utf-8")
    print(f"wrote {out / args.name}.*")


if __name__ == "__main__":
    main()

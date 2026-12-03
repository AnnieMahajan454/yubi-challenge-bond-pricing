"""Compare two bench.py result files (baseline vs current).

    python benchmarks/compare.py benchmarks/output/baseline.json benchmarks/output/results.json

Speedup is the ratio of mean throughputs. The range shown is conservative:
current CI low / baseline CI high up to current CI high / baseline CI low.
Latency rows compare p50 and p99 directly.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(base_path: str, cur_path: str, out_path: str | None = None) -> str:
    base = json.loads(Path(base_path).read_text())
    cur = json.loads(Path(cur_path).read_text())
    b_env, c_env = base["environment"], cur["environment"]
    lines = [
        "# Baseline vs current",
        "",
        f"- baseline code: {b_env['code_commit']}, current code: {c_env['code_commit']}",
        f"- same machine: {b_env['cpu']} ({c_env['logical_cpus']} logical CPUs), Python {c_env['python']}, {c_env['platform']}",
        f"- {c_env['bonds']} bonds, {c_env['repeats']} repeats each, seed {c_env['seed']}",
        "",
        "## Throughput (clean-price quotes per second)",
        "",
        "| current mode | current mean (95% CI) | vs baseline sequential | speedup | conservative range |",
        "|---|---|---|---:|---|",
    ]
    b = base["throughput"]["sequential"]
    for mode, c in cur["throughput"].items():
        ratio = c["mean_per_s"] / b["mean_per_s"]
        lo = c["ci95_low"] / b["ci95_high"]
        hi = c["ci95_high"] / b["ci95_low"]
        lines.append(
            f"| {mode} | {c['mean_per_s']} ({c['ci95_low']} – {c['ci95_high']}) | "
            f"{b['mean_per_s']} ({b['ci95_low']} – {b['ci95_high']}) | {ratio:.2f}x | {lo:.2f}x – {hi:.2f}x |"
        )
    lines += ["", "## Latency per quote, single thread", "",
              "| scenario | baseline p50 µs | current p50 µs | baseline p99 µs | current p99 µs |",
              "|---|---:|---:|---:|---:|"]
    for k, c in cur["latency"].items():
        bl = base["latency"].get(k)
        if bl:
            lines.append(f"| {k} | {bl['p50_us']} | {c['p50_us']} | {bl['p99_us']} | {c['p99_us']} |")
    text = "\n".join(lines) + "\n"
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    print(main(*sys.argv[1:4]))

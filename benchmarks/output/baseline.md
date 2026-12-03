# Benchmark results

Produced by `benchmarks/bench.py`; workload described in its docstring.

- code_commit: db74ead
- python: 3.11.9
- implementation: CPython
- platform: Windows-10-10.0.26300-SP0
- cpu: 12th Gen Intel(R) Core(TM) i7-1255U
- logical_cpus: 12
- bonds: 20000
- repeats: 5
- seed: 20261203
- settlement: 2026-06-15
- timer: time.perf_counter_ns; single-thread latencies are one call per sample

## Latency per quote (single thread, pooled over repeats)

| scenario | calls | mean µs | p50 µs | p95 µs | p99 µs |
|---|---:|---:|---:|---:|---:|
| cold_yield | 100000 | 193.16 | 107.7 | 709.6 | 1252.9 |
| cold_price | 100000 | 258.39 | 155.1 | 902.4 | 1575.4 |
| warm_yield | 100000 | 189.7 | 107.2 | 696.7 | 1222.3 |

## Throughput, clean-price quotes (yield solve + risk)

| mode | repeats | mean / s | sd | 95% CI |
|---|---:|---:|---:|---|
| sequential | 5 | 3669.5 | 332.1 | 3257.2 – 4081.7 |

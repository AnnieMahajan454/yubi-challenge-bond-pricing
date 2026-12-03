# Benchmark results

Produced by `benchmarks/bench.py`; workload described in its docstring.

- code_commit: bb1f2ee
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
| cold_yield | 100000 | 196.6 | 110.3 | 724.6 | 1279.0 |
| cold_price | 100000 | 268.14 | 159.6 | 944.5 | 1648.3 |
| warm_yield | 100000 | 72.77 | 43.7 | 249.4 | 445.2 |

## Throughput, clean-price quotes (yield solve + risk)

| mode | repeats | mean / s | sd | 95% CI |
|---|---:|---:|---:|---|
| sequential | 5 | 3725.4 | 184.8 | 3496.0 – 3954.8 |
| batch_w1 | 5 | 3675.6 | 126.3 | 3518.8 – 3832.4 |
| batch_w2 | 5 | 2928.5 | 127.1 | 2770.7 – 3086.4 |
| batch_w4 | 5 | 4128.0 | 130.8 | 3965.7 – 4290.3 |
| batch_w12 | 5 | 5122.8 | 199.2 | 4875.5 – 5370.2 |

## Scale (run once, all workers)

| bonds | workers | seconds | quotes / s | bond objects MB |
|---:|---:|---:|---:|---:|
| 10000 | 12 | 2.66 | 3756.5 | 143.9 |
| 100000 | 12 | 17.69 | 5653.4 | 1277.7 |

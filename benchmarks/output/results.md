# Benchmark results

Measured by `benchmarks/bench.py`. Synthetic bonds, fixed seed.

- python: 3.11.9
- implementation: CPython
- platform: Windows-10-10.0.26300-SP0
- cpu: 12th Gen Intel(R) Core(TM) i7-1255U
- seed: 20261203
- settlement: 2026-06-15
- timer: time.perf_counter_ns, one call per sample, single thread

| bonds | operation | calls | total s | per second | mean us | p50 us | p95 us | p99 us | max us |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1000 | build | 1000 | 0.3377 | 2960.9 | 337.74 | 182.1 | 1118.9 | 2135.3 | 11627.8 |
| 1000 | yield_quote | 1000 | 0.5349 | 1869.5 | 534.91 | 280.2 | 1980.0 | 3893.6 | 16773.4 |
| 1000 | price_quote | 1000 | 0.4944 | 2022.5 | 494.45 | 244.6 | 1677.7 | 4087.6 | 18871.9 |
| 10000 | build | 10000 | 8.6852 | 1151.4 | 868.52 | 339.1 | 2469.1 | 5281.7 | 306598.1 |
| 10000 | yield_quote | 10000 | 7.0798 | 1412.5 | 707.98 | 322.4 | 2425.8 | 4492.8 | 274322.4 |
| 10000 | price_quote | 10000 | 9.5804 | 1043.8 | 958.04 | 475.7 | 3261.1 | 6011.0 | 231518.1 |
| 100000 | build | 100000 | 74.266 | 1346.5 | 742.66 | 318.0 | 2070.7 | 3623.4 | 2286556.5 |
| 100000 | yield_quote | 100000 | 58.0815 | 1721.7 | 580.81 | 292.5 | 2176.2 | 4261.6 | 82959.0 |
| 100000 | price_quote | 100000 | 95.5483 | 1046.6 | 955.48 | 500.4 | 3403.9 | 7111.9 | 118487.6 |

# Baseline vs current

- baseline code: db74ead, current code: bb1f2ee
- same machine: 12th Gen Intel(R) Core(TM) i7-1255U (12 logical CPUs), Python 3.11.9, Windows-10-10.0.26300-SP0
- 20000 bonds, 5 repeats each, seed 20261203

## Throughput (clean-price quotes per second)

| current mode | current mean (95% CI) | vs baseline sequential | speedup | conservative range |
|---|---|---|---:|---|
| sequential | 3725.4 (3496.0 – 3954.8) | 3669.5 (3257.2 – 4081.7) | 1.02x | 0.86x – 1.21x |
| batch_w1 | 3675.6 (3518.8 – 3832.4) | 3669.5 (3257.2 – 4081.7) | 1.00x | 0.86x – 1.18x |
| batch_w2 | 2928.5 (2770.7 – 3086.4) | 3669.5 (3257.2 – 4081.7) | 0.80x | 0.68x – 0.95x |
| batch_w4 | 4128.0 (3965.7 – 4290.3) | 3669.5 (3257.2 – 4081.7) | 1.12x | 0.97x – 1.32x |
| batch_w12 | 5122.8 (4875.5 – 5370.2) | 3669.5 (3257.2 – 4081.7) | 1.40x | 1.19x – 1.65x |

## Latency per quote, single thread

| scenario | baseline p50 µs | current p50 µs | baseline p99 µs | current p99 µs |
|---|---:|---:|---:|---:|
| cold_yield | 107.7 | 110.3 | 1252.9 | 1279.0 |
| cold_price | 155.1 | 159.6 | 1575.4 | 1648.3 |
| warm_yield | 107.2 | 43.7 | 1222.3 | 445.2 |

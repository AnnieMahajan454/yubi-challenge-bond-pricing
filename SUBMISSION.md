**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine\
**Candidate Name:** Annie Mahajan\
**Institution & Roll Identifier:** Vellore Institute of Technology | 23BRS1121\
**GitHub Repository Link:** <https://github.com/AnnieMahajan454/yubi-challenge-bond-pricing>\
**Target Commit Hash:** e2428a09ddec01ce1f300e53165b1d052f5cfa4e

## 1. Problem Definition

Value fixed-coupon bonds from term sheets and market data (accrued, clean/dirty price, yield, risk), deterministically and verifiably against an independent reference. I read "price elasticity of demand" as **price sensitivity to yield** (duration, convexity, DV01); no demand model.

## 2. Solution Approach with usecase

**Use case:** a desk re-marks its bond book at end of day and checks the cash amount of trades settling tomorrow.

1. Export term sheets, holidays, quotes (yield, clean price, or z-spread over a named zero curve) and curves as CSV.
2. Bad input stops the run (exit 2) naming file and line.
3. Each quote is valued independently; a failing row gets an error, never a number (exit 1).
4. Output: table, CSV or JSON.

Trade-offs:

- **Decimal for money, float for discounting:** coupons and accrued are exact (34-digit `Decimal`); the solver iterates in doubles, where `Decimal` is too slow.
- **Accrue on unadjusted, pay on adjusted dates**, so holidays never change coupon amounts.
- **Strict inputs:** common spellings (`ACT/365 Fixed`, `MF`, `7.25%`) accepted; ambiguous ones (`30/360`, `ACT/ACT`) rejected, not guessed.

## 3. User Interface Design

CLI. `make run` builds the image (running every test) and prices the sample. `bondpricer price --bonds … --market … --holidays … --curves … [--workers N]`. Example: SYN-B01, clean 101.375 on 2026-06-15 → dirty 104.3958333333, YTM 0.0701163653.

## 4. System Architecture & Technical Approach

Thin I/O (`inputs`, `cli`) over a pure core of immutable dataclasses (`instrument`, `schedule`, `calendars`, `daycount`, `pricing`, `curve`, `risk`, `engine`, `batch`).

- Coupon = F·c·τ(period); ICMA stubs use notional periods; accrued = F·c·τ(start, settlement).
- Yield: P = Σ aᵢ(1+y/f)^(−tᵢ), tᵢ in coupon periods. Curve: P = Σ aᵢ·D(payment)/D(settlement), D = e^(−(z(t)+s)t).
- Analytic duration, convexity, DV01.
- YTM: Brent on an expanded bracket (price strictly decreasing): cannot escape, converges superlinearly; tolerance 1e-12, ≤100 iterations, else an error.

Per-bond Decimal period data is cached lazily; repeat quotes only redo float discounting. `--workers` sends ordered chunks of term sheets to processes.

## 5. Invariants, Concurrency & Edge Conditions

216 tests against QuantLib 1.44 (day counts, schedules, prices, yields, risk, zero-curve NPV) and hand-worked values. Hypothesis invariants: price strictly decreasing in yield and spread; par at issue; price→yield→price round trip; accrued zero on coupon dates; risk equals finite differences; coupon totals match closed form. Docker runs them with fixed seeds.

Edge cases: leap years, February month ends, 30/360 31st rules, double stubs, weekend plus holiday, zero time left, malformed CSVs, non-positive prices, non-convergence.

Concurrency: no shared mutable state; output identical for 1, 2 and 3 workers, across processes and decimal contexts (tested).

## 6. Empirical Benchmarks & Performance Metrics

i7-1255U (2 performance + 8 efficiency cores), Windows 11, Python 3.11.9, not isolated. 20,000 synthetic bonds (fixed seed, all conventions, 1–30y), 5 repeats, 95% CI (Student t). Baseline: same script on commit db74ead.

| clean-price quotes/s | mean | 95% CI | vs baseline |
|---|---:|---|---:|
| baseline, 1 process | 3,670 | 3,257–4,082 | — |
| current, 1 process | 3,725 | 3,496–3,955 | 1.02× |
| current, 12 workers | 5,123 | 4,876–5,370 | 1.40× |

Two workers are slower (0.80×). Caching cut warm-quote p50 from 107 to 44 µs (p99 1,222 → 445). Cold p50/p95/p99: 110/725/1,279 µs (yield), 160/945/1,648 µs (solve). 100k bonds, 12 workers: 17.7 s.

## 7. Trade-Off Analysis & Scalability Limits

Exact Decimal costs speed (about half the cold profile) but removes rounding disputes on cash. The cache trades memory for 2.4× faster repeat quotes.

At 10× (1M bonds):

1. **Memory:** each bond builds its schedule at load to validate stubs: 1.28 GB per 100k, ~13 GB for 1M.
2. **Duplicate work:** workers rebuild schedules (288 µs per bond, more than pricing). Shipping schedules instead measured slower (2,394 vs 5,761/s).
3. **Overhead:** 0.67 s process start-up on Windows; efficiency cores.

Remediation: stream term-sheet chunks so workers validate, price and discard (bounded memory, one build); persistent pool; NumPy array schedules with vectorised discounting.

## 8. AI Assistance Audit Log

Claude Code (model Claude Opus 5.5) wrote code and tests; I chose conventions and reviewed.

- **Main error:** a front stub's notional period was stepped back from the period end; for a 31 March maturity without end-of-month, 30 Sep → 30 Mar marked a regular period as a stub. A hypothesis case failed against QuantLib (100.00997 vs 100.01). Fix: derive dates from the anchor; regression test.
- **Wrong prediction:** shipping prebuilt schedules to workers was expected to help; measured 2.4× slower, dropped.
- **Regression:** an eager cache cut cold throughput 5,788 → 3,932/s; made lazy.

No expected value was changed to make a test pass.

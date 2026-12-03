# Problem 1 – High-Precision Bond Pricing Engine

- **Candidate Name:** Annie Mahajan
- **Institution & Roll Identifier:** Vellore Institute of Technology & 23BRS1121
- **GitHub Repository Link:** https://github.com/AnnieMahajan454/yubi-challenge-bond-pricing
- **Target Commit Hash:** 15f3baf976aebc6ee98af46b6c5431bbc89fa8d5

## 1. Problem definition

Price plain fixed-coupon bonds from a term sheet and settlement date (accrued, clean/dirty price, yield, risk), with every number checkable against an independent reference. "Price elasticity of demand" is not a bond-pricing quantity; I read it as **price sensitivity to yield** (duration, convexity, DV01). No demand model.

## 2. Solution approach

The user supplies CSV term sheets, holidays and quotes (yield or clean price); each bond is validated, scheduled backward from maturity, and each quote valued.

Trade-offs:

- **Decimal vs float:** day counts, coupons and accrued are `Decimal` (fixed 34-digit context); discounting and the solver use doubles, since `Decimal` powers are too slow inside iterations.
- **Street-convention yield:** discounting in coupon periods measured with the bond's own day count, reproducible in QuantLib.
- **Accrue on unadjusted dates, pay on adjusted dates**, so holidays never change coupon amounts.

## 3. User interface

```sh
make run    # docker build (runs every test), then prices the sample
bondpricer price --bonds data/sample/bonds.csv --market data/sample/market.csv --holidays data/sample/holidays.csv
```

Example: SYN-B01 at clean 101.375 on 2026-06-15 gives dirty 104.3958333333, YTM 0.0701163653. Exit codes: 0 all priced, 1 some rows failed (error, no numbers), 2 bad input.

## 4. Architecture and math

I/O (`inputs`, `cli`) sits over a pure core of immutable dataclasses: `instrument` → `schedule` → `calendars`; `engine` → `pricing` → `daycount`; `risk`.

- Coupon = F·c·τ(period); ICMA stubs use notional periods on the roll grid. Accrued = F·c·τ(start, settlement); clean = dirty − accrued.
- P(y) = Σ aᵢ(1 + y/f)^(−tᵢ), tᵢ in coupon periods.
- Macaulay = Σ(tᵢ/f)aᵢvᵗⁱ/P; modified = Macaulay/(1 + y/f); convexity = Σaᵢtᵢ(tᵢ+1)vᵗⁱ⁺²/(f²P); DV01 = modified·P·10⁻⁴ (analytic).
- YTM: Brent's method on an expanded bracket (P strictly decreasing); unlike Newton it cannot leave the bracket, yet converges superlinearly. Tolerance 1e-12, ≤100 iterations, else an error.

Schedule dates are computed from an anchor, so days never drift; cash flows become flat float tuples once, keeping solver iterations cheap.

## 5. Invariants, concurrency and edge cases

145 tests. Property tests (hypothesis) check: price strictly decreasing in yield; price 100 at par yield at issue (ICMA, and 30/360 with roll day ≤ 28; a test shows ACT/360 fails it); price → yield → price within 1e-9; accrued zero on coupon dates and linear under ACT; risk measures match finite differences within derived tolerances; total coupons equal the closed-form total per convention.

References: QuantLib 1.44 and hand-computed values. Documented difference: QuantLib steps stub reference periods from the stub date; I extend the roll grid (~1% of generated bonds, hand-tested).

Edge cases: leap years, end of February, 30/360 31st rules, stubs at both ends, weekend plus holiday, invalid dates, maturity before issue, zero or negative face, non-positive prices, non-convergent solve. Output is identical across processes and decimal contexts (tested), and Linux vs Windows (checked once).

Concurrency: no shared mutable state; concurrent runs were not tested.

## 6. Benchmarks

Single thread; Python 3.11.9, Windows 11, Intel Core i7-1255U laptop (not isolated); synthetic bonds, fixed seed.

| bonds | quote | per s | p50 µs | p95 µs | p99 µs |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100,000 | yield | 1,721.7 | 292.5 | 2,176.2 | 4,261.6 |
| 100,000 | price (solve) | 1,046.6 | 500.4 | 3,403.9 | 7,111.9 |

Other sizes: `benchmarks/output/`. No baseline run; no speedup claimed.

## 7. Trade-offs and scalability

Per-quote latency was flat from 10k to 100k bonds; 100k price quotes took 95.5 s, so 1M extrapolates (unmeasured) to ~16 minutes on one core. Profile: per-period Decimal work 52%, solver price evaluations 35%; long monthly bonds drive p99. Remediation: shard across processes (pure core, no locks), cache prepared flows, vectorise discounting (NumPy), seed the solver with a Newton step. Memory was not measured.

## 8. AI assistance audit log

Tool: Claude Code in VS Code, model Claude Opus 5.5. The AI wrote code and tests; I set conventions, reviewed.

**Main error:** the AI computed a front stub's notional period by stepping back from the period's end date. For a bond maturing 31 March with end-of-month off, that gave 30 Sep → 30 Mar, marking a regular period as a stub. A hypothesis case failed against QuantLib (100.00997 vs 100.01); printing notional dates showed 30 Mar, not 31 Mar. Fix: derive them from the anchor; regression test added.

Other real errors: coupons used Python's ambient Decimal context (fixed); zero clean price accepted (now rejected); test expectations at 28 digits; a QuantLib setup miscounting one schedule; a too-tight finite-difference tolerance. No library value was changed to make a test pass.

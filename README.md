# yubi-challenge-bond-pricing

Deterministic pricing and risk for plain fixed-coupon bonds: day counts, coupon
schedules, accrued interest, price from yield, yield from price, Macaulay and
modified duration, convexity and DV01. Prices and accrued interest are checked
against QuantLib 1.44 and against hand-computed examples.

Submission for the Engineering Campus Challenge, Problem 1: High-Precision Bond
Pricing Engine. The report is in [SUBMISSION.md](SUBMISSION.md).

## Run it

One command builds the image (installing the pinned dependencies and running the
full test suite) and prices the sample data:

```
make run
```

Without `make`:

```
docker build -t bondpricer . && docker run --rm bondpricer
```

The build fails if any test fails. The container prints one row per quote in
`data/sample/market.csv`.

### Local (Python 3.11+)

```
python -m pip install -r requirements.lock
python -m pip install --no-build-isolation --no-deps -e .
python -m pytest
bondpricer price --bonds data/sample/bonds.csv --market data/sample/market.csv --holidays data/sample/holidays.csv
bondpricer price ... --format csv|json --output results.csv
bondpricer cashflows --bonds data/sample/bonds.csv --holidays data/sample/holidays.csv --id SYN-B12
python benchmarks/bench.py            # writes benchmarks/output/
```

Exit status of `price`: 0 when every quote was priced, 1 when some rows failed
(each failed row carries an `error` and no numbers), 2 for unreadable or invalid
input files.

## Inputs

All sample data is synthetic; see [data/sample/README.md](data/sample/README.md).

| file | columns |
|---|---|
| bonds.csv | id, face_value, coupon_rate (0.0725 = 7.25%), frequency (1/2/4/12), issue_date, maturity_date, day_count, business_day_convention, calendar, redemption (per 100), eom, first_coupon, penultimate_coupon |
| holidays.csv | calendar, date, name |
| market.csv | bond_id, settlement_date, quote_type (`yield` or `clean_price`), quote |

Day counts: `ACT/360`, `ACT/365F`, `30/360 US`, `30/360 BB`, `ACT/ACT ICMA`.
Business-day conventions: `Unadjusted`, `Following`, `ModifiedFollowing`,
`Preceding`, `ModifiedPreceding`.

## Architecture

```
CSV files ─► inputs.py ─► FixedRateBond (instrument.py)
                              │ validates, builds schedule.py ─► calendars.py
                              ▼
market quote ─► engine.value_quote
                  ├─ pricing.prepare: cash flows, accrued, discount times (Decimal, daycount.py)
                  │     └─► DiscountedFlows (floats: times in coupon periods, amounts per 100)
                  ├─ yield quote: dirty_price(y)        price quote: Brent root find on dirty_price
                  └─ risk.risk_from_flows: duration, convexity, DV01 (analytic)
                              ▼
                        cli.py formats table / CSV / JSON
```

`src/bondpricer/` modules other than `inputs.py` and `cli.py` do no I/O.

| module | role |
|---|---|
| daycount.py | one function per convention, exact `Decimal` year fractions |
| calendars.py | weekends + supplied holidays, five adjustment rules |
| schedule.py | backward generation, stubs, end-of-month rule, notional periods |
| instrument.py | immutable term sheet with validation |
| pricing.py | cash flows, accrued, price/yield, Brent solver |
| risk.py | Macaulay/modified duration, convexity, DV01 |
| engine.py | one quote in, one `Valuation` out |
| inputs.py, cli.py | CSV loading and command line |

## Conventions and assumptions

- **Schedule**: generated backward from maturity (or from `penultimate_coupon`,
  giving a back stub). An issue date off the grid gives a short front stub;
  `first_coupon` gives a long one. Every date is computed from the anchor, so a
  capped day (31 → 30 Sep) never drifts into later dates.
- **End-of-month**: with `eom=true` and a month-end anchor, all schedule dates
  are month ends. The same flag switches on the SIFMA February rules of 30/360 US.
- **Accrual vs payment**: interest accrues on unadjusted dates; payment dates are
  adjusted with the bond's calendar and convention.
- **Coupon amount** = face × rate × year fraction of the period under the bond's
  day count. ACT/ACT ICMA stubs are measured against notional periods that extend
  the bond's roll grid. Under ACT/360 and ACT/365F, coupons therefore vary with
  period length.
- **Yield**: compounded at the coupon frequency f; a cash flow t coupon periods
  away is discounted by (1 + y/f)^-t. Time is counted on unadjusted coupon dates:
  in 30/360 days / (360/f) for 30/360 bonds, and in actual days over the notional
  period's actual days for ACT bonds. In the current period t is one whole period
  minus the accrued part.
- **Prices** are per 100 of face. Clean = dirty − accrued.
- **Precision**: day counts, cash flows and accrued interest are `Decimal` in a
  fixed 34-digit context, independent of the caller's context. Discounting,
  the solver and risk use IEEE double (about 15–16 significant digits).
- **Yield solver**: Brent's method on a bracket found by expansion (upper bound
  doubled from 100%, lower bound moved towards −f), absolute tolerance 1e-12 on
  the yield, at most 100 iterations; failure raises `YieldSolveError`.
- **"Price elasticity"** in the problem statement is read as price sensitivity
  to yield (duration, convexity, DV01). There is no demand model.
- **Settlement** must satisfy issue ≤ settlement < maturity. No ex-coupon period.

## Tests

`python -m pytest` runs unit, edge-case, property (hypothesis) and CLI tests.
Independent references: QuantLib 1.44 (day counts, calendars, schedules, prices,
accrued, yields, duration, convexity, BPV) and hand-computed values whose
arithmetic is written in the test comments. Duration, convexity and DV01 are
also compared with central finite differences, with tolerances derived in
`tests/test_risk.py`.

Known differences from QuantLib, kept on purpose and covered by hand-computed
tests instead (`tests/qlref.py` explains each):

1. QuantLib's 30/360 USA always applies the February rules; ours only when
   `eom=true`. Comparisons use `eom=true`.
2. A front or back stub's reference period: QuantLib steps one tenor from the
   stub's own end or start; we extend the bond's roll grid. They differ only when
   the roll day was capped or a February month end is involved (about 1% of
   generated bonds).
3. `ActualActual(ISMA, schedule)` in QuantLib counted a regular half-year as
   181/365 for one schedule with both a long front and a back stub, so the
   reference uses `ActualActual(ISMA)` with coupon reference dates instead.

## Benchmarks

`benchmarks/bench.py` times single-threaded calls on synthetic bonds at 1k, 10k
and 100k bonds. Measured results, environment and a profile are in
[benchmarks/output/](benchmarks/output/results.md).

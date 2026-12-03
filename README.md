# Bond Pricing Engine

A small, deterministic pricing library and command-line tool for plain fixed-coupon
bonds. Give it a term sheet and a market quote, and it returns the clean and dirty
price, accrued interest, yield to maturity, Macaulay and modified duration,
convexity and DV01.

I built it for the Engineering Campus Challenge, Problem 1 (High-Precision Bond
Pricing Engine). The goal I set myself was simple: **every number it prints should
be checkable against something I did not write.** So the test suite compares the
engine with QuantLib 1.44 and with hand-worked examples, and it writes down every
place where the two disagree and why.

The write-up for the judges is in [SUBMISSION.md](SUBMISSION.md).

---

## Contents

1. [Quick start](#quick-start)
2. [What you get](#what-you-get)
3. [How I know the numbers are right](#how-i-know-the-numbers-are-right)
4. [How it works](#how-it-works)
5. [Conventions and assumptions](#conventions-and-assumptions)
6. [Using the CLI](#using-the-cli)
7. [Running without Docker](#running-without-docker)
8. [Tests](#tests)
9. [Benchmarks](#benchmarks)
10. [Project layout](#project-layout)
11. [Limitations and next steps](#limitations-and-next-steps)

---

## Quick start

You need Docker. One command builds the image, runs the full test suite inside it
and prices the sample book:

```sh
make run
```

No `make`? This does the same thing:

```sh
docker build -t bondpricer . && docker run --rm bondpricer
```

If any test fails, the image does not build. On my laptop, `make run` from a fresh
clone with an empty build cache finished in under a minute (base image already
downloaded).

## What you get

Running the sample prints one row per quote (trimmed here to five bonds):

```text
bond_id  settlement     clean_price     dirty_price  accrued_per_100           ytm  modified_duration       convexity  dv01_per_100
SYN-B01  2026-06-15  101.3750000000  104.3958333333     3.0208333333  0.0701163653       5.6093340380   40.1610651608  0.0585591101
SYN-B03  2026-06-15   99.8200000000  100.2936111111     0.4736111111  0.0563111400       3.4782873905   13.8028588460  0.0348850003
SYN-B05  2026-06-15   98.6000000000  101.3280110497     2.7280110497  0.0677787070       5.7286172620   41.3633423063  0.0580469393
SYN-B09  2026-06-15   63.2500000000   63.2500000000     0.0000000000  0.1002543379       4.3576474847   22.9496735635  0.0275621203
SYN-B12  2026-06-15  100.1839062779  101.8151562779     1.6312500000  0.0665000000       0.7263953774    0.7198998175  0.0073958059
```

Where a row was quoted with a clean price, the engine solved for the yield. Where
it was quoted with a yield, it computed the price. Prices are per 100 of face value
and yields are decimals (`0.0701` = 7.01%).

What the engine supports:

- **Day counts:** ACT/360, ACT/365 Fixed, 30/360 US (SIFMA, with the February
  rules), 30/360 Bond Basis (ISDA) and ACT/ACT ICMA, each as its own function.
- **Schedules:** generated backward from maturity, with short or long front stubs,
  back stubs, an explicit end-of-month rule and business-day adjustment against a
  holiday list you supply.
- **Pricing:** accrued interest, dirty and clean price from yield, and yield from
  clean price using a bracketed Brent solver with a fixed tolerance and iteration
  limit.
- **Risk:** Macaulay and modified duration, convexity and DV01, all analytic.
- **Output:** a readable table, CSV or JSON, and a cash-flow listing for any bond.

The problem statement mentions "price elasticity of demand". That isn't a
bond-pricing quantity, so I read it as the bond's price sensitivity to yield
(duration, convexity, DV01). There is no demand model here.

## How I know the numbers are right

This is the part I spent the most time on.

| check | against what |
|---|---|
| day counts, calendars, schedules | QuantLib 1.44, on hundreds of random dates and bonds per run |
| prices, accrued interest, yields | QuantLib 1.44 `FixedRateBond` + `BondFunctions` |
| duration, convexity, BPV | QuantLib 1.44, plus central finite differences |
| specific cases (stubs, leap years, month ends, zero coupons) | hand-worked examples, with the arithmetic written in the test comments |
| sample book | every quote in `data/sample/market.csv` is re-priced in QuantLib by a test |

Property tests (with [hypothesis](https://hypothesis.readthedocs.io)) also check
the invariants that must hold whatever the inputs: price falls as yield rises,
price → yield → price comes back to where it started, accrued interest is zero on
coupon dates, and so on (full list under [Tests](#tests)).

**Where QuantLib and this engine differ on purpose.** I kept three differences and
documented them in [tests/qlref.py](tests/qlref.py):

1. QuantLib's 30/360 USA always applies the February rules. SIFMA applies them only
   to end-of-month bonds, and so does this engine (`eom` flag).
2. For a stub period, QuantLib steps one coupon period back from the stub's own
   date to find the reference period. I extend the bond's regular coupon dates
   instead, which is how ICMA defines it. The two only differ when a day of the
   month was capped (31 Mar → 30 Sep → 30 Mar) or a February month end is involved.
   That's about 1% of randomly generated bonds; those cases are covered by
   hand-worked tests instead.
3. QuantLib's `ActualActual(ISMA, schedule)` counted a regular half-year as
   181/365 for one schedule with stubs at both ends, so the reference uses the
   reference-date form of the same day counter.

## How it works

```text
 CSV files ──► inputs.py ──► FixedRateBond (instrument.py)
                                 │  validates the term sheet and builds its schedule
                                 ▼
                             schedule.py ──► calendars.py
                                 │
 market quote ──► engine.value_quote
                    ├─ pricing.prepare     cash flows, accrued, discount times
                    │                      (exact Decimal, using daycount.py)
                    ├─ yield quote         dirty_price(y)
                    ├─ price quote         Brent root-find on dirty_price(y) = target
                    └─ risk.py             duration, convexity, DV01 (analytic)
                                 │
                                 ▼
                             cli.py ──► table / CSV / JSON
```

Only `inputs.py` and `cli.py` touch files or the terminal. Everything else is pure
functions over immutable dataclasses, so the same input always gives the same
output, and bonds can be valued in parallel without locks.

| module | what it does |
|---|---|
| `daycount.py` | one function per day-count convention, returning exact `Decimal` fractions |
| `calendars.py` | weekends plus a supplied holiday list; Following, Modified Following, Preceding, Modified Preceding, Unadjusted |
| `schedule.py` | backward schedule generation, stubs, end-of-month rule, notional periods for stubs |
| `instrument.py` | the term sheet; rejects bad inputs when it is built |
| `pricing.py` | cash flows, accrued interest, price from yield, yield from price |
| `risk.py` | Macaulay and modified duration, convexity, DV01 |
| `engine.py` | one bond and one quote in, one `Valuation` out |
| `inputs.py`, `cli.py` | CSV loading and the command line |

**The maths, briefly.** With coupon frequency `f`, cash flows `aᵢ` per 100 face,
times `tᵢ` measured in coupon periods and `v = 1/(1 + y/f)`:

```text
dirty price  P = Σ aᵢ · v^tᵢ
Macaulay     D = Σ (tᵢ/f) · aᵢ · v^tᵢ / P
modified        = D / (1 + y/f)
convexity    C = Σ aᵢ · tᵢ(tᵢ+1) · v^(tᵢ+2) / (f² · P)
DV01            = modified · P · 0.0001
clean price     = dirty price − accrued interest
```

For yield from price, the engine brackets the root (price is strictly decreasing in
yield, so the bracket always exists for a positive price) and runs Brent's method
with an absolute yield tolerance of 1e-12 and at most 100 iterations. If it can't
bracket the root or converge, it raises `YieldSolveError` rather than returning a
number.

## Conventions and assumptions

- **Schedule:** built backward from maturity, or from `penultimate_coupon` if given
  (a back stub). If the issue date isn't on the coupon grid you get a short front
  stub; `first_coupon` gives a long one. Each date is computed directly from the
  anchor date, so a capped day (31 → 30 Sep) never drifts into later dates.
- **End-of-month rule:** with `eom=true` and a month-end anchor, every coupon date
  is a month end. The same flag switches on the SIFMA February rules for 30/360 US.
- **Accrual vs payment:** interest accrues on the unadjusted coupon dates; the
  money is paid on the business-day-adjusted date.
- **Coupon amount:** face × rate × the year fraction of the period under the bond's
  day count. ACT/ACT ICMA stubs are measured against notional periods. Under
  ACT/360 and ACT/365F this means coupons vary slightly with period length.
- **Yield:** compounded at the coupon frequency. A cash flow `t` coupon periods away
  is discounted by `(1 + y/f)^-t`, with `t` counted on unadjusted dates (30/360 days
  for 30/360 bonds; actual days over the period's actual days otherwise). In the
  current period, `t` is one full period minus the part already accrued.
- **Precision:** day counts, coupons and accrued interest are `Decimal` in a fixed
  34-digit context that doesn't depend on the caller's settings. Discounting, the
  solver and risk use standard double precision (about 15–16 significant digits).
- **Settlement** must be on or after issue and before maturity. There is no
  ex-coupon period.

## Using the CLI

```sh
bondpricer price --bonds data/sample/bonds.csv \
                 --market data/sample/market.csv \
                 --holidays data/sample/holidays.csv \
                 [--format table|csv|json] [--output results.csv] \
                 [--tol 1e-12] [--max-iter 100]

bondpricer cashflows --bonds data/sample/bonds.csv \
                     --holidays data/sample/holidays.csv --id SYN-B12
```

**Inputs** (all sample data is synthetic; see [data/sample/README.md](data/sample/README.md)):

| file | columns |
|---|---|
| `bonds.csv` | `id, face_value, coupon_rate, frequency, issue_date, maturity_date, day_count, business_day_convention, calendar, redemption, eom, first_coupon, penultimate_coupon` |
| `holidays.csv` | `calendar, date, name` |
| `market.csv` | `bond_id, settlement_date, quote_type, quote` (`quote_type` is `yield` or `clean_price`) |

Accepted values: day counts `ACT/360`, `ACT/365F`, `30/360 US`, `30/360 BB`,
`ACT/ACT ICMA`; business-day conventions `Unadjusted`, `Following`,
`ModifiedFollowing`, `Preceding`, `ModifiedPreceding`; frequency 1, 2, 4 or 12.

**Exit codes:** `0` when every quote was priced; `1` when some rows failed (each
failed row shows the reason in the `error` column and no numbers); `2` when an input
file is missing or invalid (for example `2023-02-30` as a date, or a negative face
value).

The `cashflows` command shows how payment dates move past weekends and holidays.
Here, 20 March 2027 is a Saturday and Monday the 22nd is a holiday in the sample
calendar, so the last payment lands on Tuesday:

```text
accrual_start,accrual_end,payment_date,kind,amount
2024-12-20,2025-03-20,2025-03-20,coupon,12937.5000000000
...
2026-12-20,2027-03-20,2027-03-23,coupon,12937.5000000000
2026-12-20,2027-03-20,2027-03-23,redemption,750000.0000000000
```

## Running without Docker

Python 3.11 or newer:

```sh
python -m pip install -r requirements.lock
python -m pip install --no-build-isolation --no-deps -e .
python -m pytest
bondpricer price --bonds data/sample/bonds.csv --market data/sample/market.csv --holidays data/sample/holidays.csv
```

`requirements.lock` pins every package to an exact version. The engine itself has
no runtime dependencies; pytest, hypothesis and QuantLib are only for the tests.

## Tests

```sh
python -m pytest          # 145 tests, about 10–15 seconds
```

| file | covers |
|---|---|
| `test_daycount.py` | each convention; leap years; end of February; 30/360 rules for the 31st; QuantLib on random dates |
| `test_calendars.py` | weekends, holidays, the modified rules at month ends; QuantLib's bespoke calendar |
| `test_schedule.py` | regular schedules, short and long front stubs, back stubs, both at once, end-of-month on and off, no day drift, weekend and holiday adjustment; QuantLib schedules |
| `test_instrument.py` | invalid term sheets: zero or negative face, bad frequency, maturity before issue, unknown conventions |
| `test_pricing.py` | hand-worked prices and accrued interest, QuantLib comparison, invariants, failure cases |
| `test_risk.py` | hand-worked duration and convexity, QuantLib comparison, finite differences |
| `test_cli.py` | sample run, every sample quote vs QuantLib, bad files, per-row failures, determinism |

Invariants checked with hypothesis:

- price is strictly decreasing in yield;
- at issue, price at a yield equal to the coupon rate is exactly 100 (ACT/ACT ICMA,
  and 30/360 with a roll day up to the 28th; a separate test shows ACT/360 does
  *not* satisfy this, as expected);
- price → yield → price returns the same price within 1e-9;
- accrued interest is zero on every coupon date and grows linearly within the
  period under the ACT conventions;
- duration, convexity and DV01 match central finite differences within tolerances
  derived in the test file;
- total coupons equal the closed-form total for each convention.

Failure tests make sure bad inputs raise a clear error instead of returning a number:
invalid dates, maturity before settlement, zero or negative face value, non-positive
prices and a yield solve that can't converge within its iteration limit.
Determinism is checked both within one process and across two separate processes,
and results don't change if the caller alters Python's global decimal settings.

## Benchmarks

`python benchmarks/bench.py` times single-threaded calls on synthetic bonds. These
are the numbers from my laptop (Python 3.11.9, Windows 11, Intel Core i7-1255U),
measured once; the full tables, environment and a profile are in
[benchmarks/output/](benchmarks/output/results.md).

| bonds | operation | quotes per second | p50 | p95 | p99 |
|---:|---|---:|---:|---:|---:|
| 100,000 | price from yield, plus risk | 1,721.7 | 292.5 µs | 2,176.2 µs | 4,261.6 µs |
| 100,000 | yield from clean price, plus risk | 1,046.6 | 500.4 µs | 3,403.9 µs | 7,111.9 µs |

A few honest caveats:

- The laptop wasn't isolated, so the maximum latencies are noisy.
- I didn't run an optimised baseline, so there's no speedup claim.
- Long bonds that pay monthly have the most periods, and they make up the slow tail.

## Project layout

```text
yubi-challenge-bond-pricing/
├── README.md            this file
├── SUBMISSION.md        the report for the challenge
├── Dockerfile           installs from the lockfile, runs every test, prices the sample
├── Makefile             make run / test / bench
├── pyproject.toml
├── requirements.lock    exact versions
├── src/bondpricer/      the engine
├── tests/               unit, property, edge-case and CLI tests (+ QuantLib adapter)
├── data/sample/         synthetic term sheets, holidays and quotes
└── benchmarks/          bench.py and its measured output
```

## Limitations and next steps

- Plain fixed-rate bonds only: no call or put options, sinking funds, floating
  coupons or ex-coupon periods.
- One yield per bond. Pricing off a full yield curve isn't in scope.
- Single-threaded. The core is pure, so sharding bonds across processes is the
  obvious next step. After that would come caching prepared cash flows per
  settlement date and vectorising the discounting with NumPy.
- Memory use at very large bond counts hasn't been measured.

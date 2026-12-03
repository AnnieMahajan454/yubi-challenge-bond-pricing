# Bond Pricing Engine

A small, deterministic pricing library and command-line tool for plain fixed-coupon
bonds. Give it a term sheet and a market quote (a yield, a clean price, or a spread
over a zero curve), and it returns the clean and dirty price, accrued interest, yield
to maturity, Macaulay and modified duration, convexity and DV01.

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

If any test fails, the image does not build. The base image is pinned by digest,
Python packages come from a lockfile, and the property tests run with fixed seeds,
so every build runs exactly the same checks.

On my laptop, `make run` from a fresh clone with an empty Docker build cache took
76 seconds, 218 tests included. The base image was already downloaded; pulling it
adds whatever a ~50 MB download takes on your connection.

## What you get

Running the sample prints one row per quote (trimmed here to six rows):

```text
bond_id  settlement     clean_price     dirty_price  accrued_per_100           ytm  modified_duration       convexity  dv01_per_100  error
SYN-B01  2026-06-15  101.3750000000  104.3958333333     3.0208333333  0.0701163653       5.6093340380   40.1610651608  0.0585591101
SYN-B01  2026-06-15  101.3260389234  104.3468722567     3.0208333333  0.0702000000       5.6086066994   40.1532568806  0.0585240567
SYN-B03  2026-06-15   99.8200000000  100.2936111111     0.4736111111  0.0563111400       3.4782873905   13.8028588460  0.0348850003
SYN-B09  2026-06-15   63.2500000000   63.2500000000     0.0000000000  0.1002543379       4.3576474847   22.9496735635  0.0275621203
SYN-B12  2026-06-15  100.1839062779  101.8151562779     1.6312500000  0.0665000000       0.7263953774    0.7198998175  0.0073958059
SYN-B01  2026-06-15  102.9512877757  105.9721211090     3.0208333333  0.0674502036       5.6325050927   40.4102106160  0.0596888512
```

The first SYN-B01 row was quoted as a clean price, so the engine solved for the
yield. The second was quoted as a yield, so it computed the price. The last row
prices the same bond off the sample zero curve, and the yield shown is the one
implied by that price. Prices are per 100 of face value and yields are decimals
(`0.0701` = 7.01%). `--format csv` and `--format json` add the quote, the accrued
and DV01 in currency, Macaulay duration and the next payment date.

What the engine supports:

- **Day counts:** ACT/360, ACT/365 Fixed, 30/360 US (SIFMA, with the February
  rules), 30/360 Bond Basis (ISDA) and ACT/ACT ICMA, each as its own function.
- **Schedules:** generated backward from maturity, with short or long front stubs,
  back stubs, an explicit end-of-month rule and business-day adjustment against a
  holiday list you supply.
- **Market data:** a yield, a clean price, or a z-spread over a named zero curve
  (continuously compounded zero rates at pillar tenors).
- **Pricing:** accrued interest, dirty and clean price from yield or from a curve,
  and yield from clean price using a bracketed Brent solver with a fixed tolerance
  and iteration limit.
- **Risk:** Macaulay and modified duration, convexity and DV01, all analytic.
- **Batch:** `--workers N` spreads quotes over N processes; the output is the same
  as with one.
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
| zero-curve prices with a spread | QuantLib 1.44 `ZeroCurve` + `ZeroSpreadedTermStructure`, `CashFlows.npv` |
| specific cases (stubs, leap years, month ends, zero coupons) | hand-worked examples, with the arithmetic written in the test comments |
| sample book | every quote in `data/sample/market.csv` is re-priced in QuantLib by a test |
| messy input files | a file with alias spellings, odd header case, `7.25%` and blank lines must price exactly like the clean version |
| hostile input files | randomly generated garbage files and extreme numbers (yields near −100%, prices of 1e-9 and 1e9, a −50% spread, settlement a day before maturity) go through the real CLI: never a traceback, never a non-finite number |

Property tests (with [hypothesis](https://hypothesis.readthedocs.io)) also check
the invariants that must hold whatever the inputs: price falls as yield rises,
price → yield → price comes back to where it started, accrued interest is zero on
coupon dates, and so on (full list under [Tests](#tests)). Bonds, dates, rates and
curves in those tests are generated at random, so the engine is exercised far
outside the sample data.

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
 market quotes ──► batch.value_many (1 process, or N in ordered chunks)
                    └─ engine.value_quote, per quote
                         ├─ pricing.prepare    cash flows, accrued, discount times
                         │                     (exact Decimal via daycount.py, cached per bond)
                         ├─ yield quote        dirty_price(y)
                         ├─ price quote        Brent root-find on dirty_price(y) = target
                         ├─ curve quote        curve.py: Σ flow · D(pay date) / D(settlement)
                         └─ risk.py            duration, convexity, DV01 (analytic)
                                 │
                                 ▼
                             cli.py ──► table / CSV / JSON
```

Only `inputs.py` and `cli.py` touch files or the terminal. Everything else is pure
functions over immutable dataclasses, so the same input always gives the same
output, and bonds can be valued in parallel without locks.

| module | what it does |
|---|---|
| `daycount.py` | one function per day-count convention, returning exact `Decimal` fractions; parses names and aliases |
| `calendars.py` | weekends plus a supplied holiday list; Following, Modified Following, Preceding, Modified Preceding, Unadjusted |
| `schedule.py` | backward schedule generation, stubs, end-of-month rule, notional periods for stubs |
| `instrument.py` | the term sheet; rejects bad inputs when it is built |
| `pricing.py` | cash flows, accrued interest, price from yield, yield from price, the per-bond period cache |
| `curve.py` | zero curve (linear in the zero rate, flat beyond the ends) and pricing off it with a z-spread |
| `risk.py` | Macaulay and modified duration, convexity, DV01 |
| `engine.py` | one bond and one quote in, one `Valuation` out |
| `batch.py` | runs many quotes in one or several processes, results in input order |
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

Off a curve, the dirty price is `Σ aᵢ · D(Tᵢ) / D(T_S)`, where
`D(T) = exp(−(z(T) + s) · T)`, `z` is the interpolated zero rate, `s` the z-spread,
`Tᵢ` the time to the actual payment date and `T_S` the time to settlement (ACT/365F
from the curve date). Dividing by `D(T_S)` means a curve dated before settlement
still discounts correctly.

For yield from price, the engine brackets the root (price is strictly decreasing in
yield, so the bracket always exists for a positive price) and runs Brent's method
with an absolute yield tolerance of 1e-12 and at most 100 iterations. If it can't
bracket the root or converge, it raises `YieldSolveError` rather than returning a
number.

**Caching.** The first quote on a bond computes its period lengths and coupon
amounts in `Decimal` and keeps them on the bond. A second quote on the same bond
(another settlement date, a different quote type) reuses them and only redoes the
float discounting. Results are bit-for-bit the same either way; a test checks it.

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
- **Zero curve:** continuously compounded zero rates at pillar tenors in years
  (ACT/365F from the curve date), linear in the rate between pillars and flat
  beyond the first and last. Cash flows are discounted to the adjusted payment date.
- **Precision:** day counts, coupons and accrued interest are `Decimal` in a fixed
  34-digit context that doesn't depend on the caller's settings. Discounting, the
  solver and risk use standard double precision (about 15–16 significant digits).
- **Settlement** must be on or after issue and before maturity. There is no
  ex-coupon period.
- **Zero time left:** under 30/360, settling on 30 October against a 31 October
  final payment counts as zero days, so every remaining flow is due "now" and no
  yield exists. The engine says so instead of returning a number.

## Using the CLI

```sh
bondpricer price --bonds data/sample/bonds.csv \
                 --market data/sample/market.csv \
                 --holidays data/sample/holidays.csv \
                 --curves data/sample/curves.csv \
                 [--format table|csv|json] [--output results.csv] \
                 [--workers N] [--tol 1e-12] [--max-iter 100]

bondpricer cashflows --bonds data/sample/bonds.csv \
                     --holidays data/sample/holidays.csv --id SYN-B12
```

`--workers 0` uses every CPU. `--holidays` and `--curves` are optional; a quote
that names a curve needs `--curves`.

**Inputs** (all sample data is synthetic; see [data/sample/README.md](data/sample/README.md)):

| file | columns |
|---|---|
| `bonds.csv` | `id, face_value, coupon_rate, frequency, issue_date, maturity_date, day_count`, and optionally `business_day_convention, calendar, redemption, eom, first_coupon, penultimate_coupon` |
| `holidays.csv` | `calendar, date, name` |
| `market.csv` | `bond_id, settlement_date, quote_type, quote`, and `curve` for curve quotes. `quote_type` is `yield`, `clean_price` or `curve` (the quote is then a z-spread) |
| `curves.csv` | `curve, reference_date, tenor_years, zero_rate`, one row per pillar |

Header names are case-insensitive and the optional columns can be left out.

**Accepted spellings.** Rates and spreads can be written `0.0725`, `7.25%` or (for
spreads) `45bp`. A bare number above 1, like `7.25`, is rejected because it looks
like a percentage without the sign. Frequency can be `2`, `semiannual`,
`semi-annual`, `quarterly` and so on. Day counts accept the usual names, such as
`ACT/365F`, `Actual/365 (Fixed)`, `30U/360`, `30/360 ISDA`, `Bond Basis`
and `ACT/ACT ICMA`. Business-day conventions accept `MF`,
`Modified Following`, `F`, `None` and so on. Names that mean different things in
different markets are **rejected with an explanation** rather than guessed:
`30/360` (SIFMA or Bond Basis?), `ACT/365` (fixed or actual?) and `ACT/ACT`
(ICMA or ISDA?).

**Exit codes:** `0` when every quote was priced; `1` when some rows failed (each
failed row shows the reason in the `error` column and no numbers); `2` when an input
file is missing or invalid (for example `2023-02-30` as a date, a negative face
value or an unknown curve name).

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
bondpricer price --bonds data/sample/bonds.csv --market data/sample/market.csv \
                 --holidays data/sample/holidays.csv --curves data/sample/curves.csv
```

`requirements.lock` pins every package to an exact version. The engine itself has
no runtime dependencies; pytest, hypothesis and QuantLib are only for the tests.

## Tests

```sh
python -m pytest                          # 218 tests, about 20 seconds, random seeds
HYPOTHESIS_PROFILE=ci python -m pytest    # fixed seeds, as in the Docker build
```

| file | covers |
|---|---|
| `test_daycount.py` | each convention; leap years; end of February; 30/360 rules for the 31st; QuantLib on random dates |
| `test_calendars.py` | weekends, holidays, the modified rules at month ends; QuantLib's bespoke calendar |
| `test_schedule.py` | regular schedules, short and long front stubs, back stubs, both at once, end-of-month on and off, no day drift, weekend and holiday adjustment; QuantLib schedules |
| `test_instrument.py` | invalid term sheets: zero or negative face, bad frequency, maturity before issue, unknown conventions |
| `test_pricing.py` | hand-worked prices and accrued interest, QuantLib comparison, invariants, failure cases, zero time left |
| `test_risk.py` | hand-worked duration and convexity, QuantLib comparison, finite differences |
| `test_curve.py` | hand-worked curve prices, interpolation, payment-date discounting, QuantLib zero curve with spread, invalid curves |
| `test_inputs.py` | aliases, ambiguous names, percentages, header case, blank lines, empty files |
| `test_batch.py` | parallel equals sequential, cached equals fresh, the CLI gives the same output for any worker count |
| `test_cli.py` | sample run, every sample quote vs QuantLib, bad files, per-row failures, curve quotes, determinism |
| `test_adversarial.py` | random garbage files and extreme-but-valid numbers through the real CLI, with 1 and 2 workers |

Invariants checked with hypothesis:

- price is strictly decreasing in yield, and in the z-spread over a curve;
- at issue, price at a yield equal to the coupon rate is exactly 100 (ACT/ACT ICMA,
  and 30/360 with a roll day up to the 28th; a separate test shows ACT/360 does
  *not* satisfy this, as expected);
- price → yield → price returns the same price within a tolerance derived from the
  solver's;
- accrued interest is zero on every coupon date and grows linearly within the
  period under the ACT conventions;
- duration, convexity and DV01 match central finite differences within tolerances
  derived in the test file;
- total coupons equal the closed-form total for each convention.

Failure tests make sure bad inputs raise a clear error instead of returning a number:
invalid dates, maturity before settlement, zero or negative face value, non-positive
prices, ambiguous conventions, unknown or malformed curves and a yield solve that
can't converge within its iteration limit. `test_adversarial.py` fuzzes the whole
command line: every row is either priced with finite, self-consistent numbers or
refused with a message, and the program never crashes. Determinism is checked within one
process, across two separate processes, across worker counts, and when the caller
changes Python's global decimal settings.

## Benchmarks

```sh
python benchmarks/bench.py                                   # writes benchmarks/output/results.*
python benchmarks/compare.py benchmarks/output/baseline.json benchmarks/output/results.json
```

The workload is 20,000 synthetic bonds (fixed seed, all five day counts, 1–30 year
tenors, every frequency), each scenario repeated 5 times. Throughput is reported as
a mean with a 95% confidence interval (Student t). The baseline is the same script
run on the code before the cache and the batch mode (commit `db74ead`).

Machine: Intel Core i7-1255U (2 performance + 8 efficiency cores, 12 threads),
Windows 11, Python 3.11.9, a laptop that was not isolated.

**Throughput**, clean-price quotes (yield solve plus risk) per second:

| mode | mean | 95% CI | vs baseline |
|---|---:|---|---:|
| baseline, 1 process | 3,670 | 3,257 – 4,082 | — |
| current, 1 process | 3,725 | 3,496 – 3,955 | 1.02× |
| current, 2 workers | 2,929 | 2,771 – 3,086 | 0.80× |
| current, 4 workers | 4,128 | 3,966 – 4,290 | 1.12× |
| current, 12 workers | 5,123 | 4,876 – 5,370 | 1.40× |

**Latency per quote**, single thread, 100,000 calls each:

| scenario | p50 | p95 | p99 | baseline p50 |
|---|---:|---:|---:|---:|
| first quote on a bond, yield given | 110 µs | 725 µs | 1,279 µs | 108 µs |
| first quote on a bond, price given (solve) | 160 µs | 945 µs | 1,648 µs | 155 µs |
| repeat quote on a bond, yield given | 44 µs | 249 µs | 445 µs | 107 µs |

**Scale**, 12 workers: 10,000 bonds in 2.66 s and 100,000 bonds in 17.7 s. The bond
objects for 100,000 bonds take 1.28 GB.

What the numbers say, honestly:

- The cache is the clear win: repeat quotes are about 2.4× faster. First quotes
  are unchanged, as they should be.
- Parallelism helps less than the core count suggests. I measured where the time
  goes: starting the process pool costs 0.67 s on Windows, and each worker
  rebuilds the schedule of every bond it receives (288 µs per bond, more than
  pricing it). Sending prebuilt schedules instead was slower (2,394 vs 5,761 per
  second), because pickling them costs more than rebuilding. With only 2
  performance cores, 2 workers lose to 1 process.
- Full tables, the environment and a cProfile of the pricing path are in
  [benchmarks/output/](benchmarks/output/), including
  [comparison.md](benchmarks/output/comparison.md).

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
├── data/sample/         synthetic term sheets, holidays, quotes and a zero curve
└── benchmarks/          bench.py, compare.py and their measured output
```

## Limitations and next steps

- Plain fixed-rate bonds only: no call or put options, sinking funds, floating
  coupons or ex-coupon periods.
- Curves are given as zero rates. Bootstrapping a curve from par yields or
  deposit and swap quotes is not included.
- Memory: every bond builds its schedule when it is loaded, to catch bad stub
  dates early. That is 1.28 GB per 100,000 bonds, so a million bonds would not fit
  on this laptop. The fix is to stream term sheets in chunks to the workers, which
  validate, price and discard them, so memory stays bounded and each schedule is
  built once.
- After that: a persistent worker pool, and schedules stored as NumPy arrays with
  vectorised discounting.
- The base image is pinned for reproducibility, so it does not pick up OS security
  patches by itself; bumping the digest is a deliberate step.

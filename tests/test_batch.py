"""Parallel batch valuation and the per-bond cache: same answers, same order."""

import pickle
import random
from datetime import date, timedelta
from decimal import Decimal

import pytest

from bondpricer.batch import Job, resolve_workers, value_many
from bondpricer.cli import main
from bondpricer.engine import value_quote
from bondpricer.instrument import FixedRateBond
from bondpricer.pricing import PricingError, cash_flows, clean_price

DCS = ["ACT/360", "ACT/365F", "30/360 US", "30/360 BB", "ACT/ACT ICMA"]


def random_book(n, seed=11):
    rng = random.Random(seed)
    bonds = []
    for i in range(n):
        issue = date(2015, 1, 1) + timedelta(days=rng.randrange(0, 4000))
        bonds.append(FixedRateBond(
            f"R{i}", Decimal(1000), Decimal(rng.randint(0, 1200)) / 10000, rng.choice([1, 2, 4, 12]),
            issue, issue + timedelta(days=rng.randint(200, 11000)), rng.choice(DCS), eom=rng.random() < 0.5,
        ))
    return bonds


def jobs_for(bonds, seed=5):
    rng = random.Random(seed)
    jobs = []
    for b in bonds:
        s = date(2026, 6, 15)
        jobs.append(Job(b, s, "yield", rng.uniform(0.0, 0.12)))
        jobs.append(Job(b, s, "clean_price", rng.uniform(80, 120)))
    return jobs


def as_text(outcomes):
    return [repr(o) for o in outcomes]


def test_parallel_equals_sequential_in_order():
    jobs = jobs_for(random_book(150))
    seq = value_many(jobs, workers=1)
    par = value_many(jobs, workers=3)
    assert as_text(par) == as_text(seq)
    # Some bonds mature before settlement, so errors are part of the comparison.
    assert any(o.error for o in seq) and any(o.valuation for o in seq)


def test_batch_matches_value_quote():
    jobs = jobs_for(random_book(40, seed=3))
    for job, out in zip(jobs, value_many(jobs, workers=1)):
        try:
            assert out.valuation == value_quote(job.bond, job.settlement, job.quote_type, job.quote)
        except PricingError as exc:
            assert out.error.endswith(str(exc))


def test_cached_table_gives_same_answers_as_fresh_bond():
    # Price one bond object at many settlement dates (its period cache fills up and
    # is reused) and compare every result with a brand-new, uncached copy.
    template = random_book(1, seed=21)[0]
    fields = {k: getattr(template, k) for k in template.__dataclass_fields__}
    reused = FixedRateBond(**fields)
    s = template.issue_date
    while s < template.maturity_date:
        fresh = FixedRateBond(**fields)
        y = 0.05
        assert value_quote(reused, s, "yield", y) == value_quote(fresh, s, "yield", y)
        p = clean_price(fresh, s, 0.061)
        assert value_quote(reused, s, "clean_price", p) == value_quote(FixedRateBond(**fields), s, "clean_price", p)
        s += timedelta(days=37)
    assert cash_flows(reused) == cash_flows(FixedRateBond(**fields))


def test_cache_does_not_affect_equality_hash_or_pickling():
    a = random_book(1, seed=8)[0]
    b = FixedRateBond(**{k: getattr(a, k) for k in a.__dataclass_fields__})
    value_quote(a, date(2026, 6, 15) if a.maturity_date > date(2026, 6, 16) else a.issue_date, "yield", 0.05)
    assert "_period_table" in a.__dict__ and "_period_table" not in b.__dict__
    assert a == b and hash(a) == hash(b) and repr(a) == repr(b)
    assert pickle.loads(pickle.dumps(a)) == a


def test_resolve_workers():
    assert resolve_workers(1) == 1
    assert resolve_workers(0) >= 1
    with pytest.raises(ValueError):
        resolve_workers(-1)


def test_cli_rejects_negative_workers(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["price", "--bonds", "x", "--market", "y", "--workers", "-1"])
    assert exc.value.code == 2


def test_cli_output_same_for_any_worker_count(tmp_path, capsys):
    from pathlib import Path

    sample = Path(__file__).resolve().parents[1] / "data" / "sample"
    base = ["price", "--bonds", str(sample / "bonds.csv"), "--market", str(sample / "market.csv"),
            "--holidays", str(sample / "holidays.csv"), "--curves", str(sample / "curves.csv"),
            "--format", "csv"]
    main(base)
    one = capsys.readouterr().out
    main(base + ["--workers", "2"])
    two = capsys.readouterr().out
    assert one == two and one.count("\n") == 18

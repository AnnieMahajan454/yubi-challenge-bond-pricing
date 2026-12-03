"""Value many quotes, optionally across processes.

Every valuation is a pure function of (bond, settlement, quote), so quotes can
be split across worker processes with no shared state or locking. Results come
back in input order and are identical to a single-process run: each worker runs
the same code on the same inputs.

Processes rather than threads, because the work is CPU-bound Python and the GIL
would serialise threads. Starting a pool costs a fraction of a second, so it
only pays off for large batches; workers=1 (the default) stays in-process.
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import date
from typing import Sequence

from .curve import ZeroCurve
from .engine import Valuation, value_quote
from .instrument import FixedRateBond
from .pricing import DEFAULT_MAX_ITER, DEFAULT_TOL, PricingError


@dataclass(frozen=True)
class Job:
    bond: FixedRateBond
    settlement: date
    quote_type: str
    quote: float
    curve: ZeroCurve | None = None


@dataclass(frozen=True)
class Outcome:
    valuation: Valuation | None
    error: str  # "" when valuation is set


def _run_one(job: Job, tol: float, max_iter: int) -> Outcome:
    try:
        return Outcome(value_quote(job.bond, job.settlement, job.quote_type, job.quote, tol, max_iter, job.curve), "")
    except PricingError as exc:
        return Outcome(None, f"{type(exc).__name__}: {exc}")


def _run_chunk(args: tuple[Sequence[Job], float, int]) -> list[Outcome]:
    jobs, tol, max_iter = args
    return [_run_one(j, tol, max_iter) for j in jobs]


def resolve_workers(workers: int) -> int:
    """0 means one worker per CPU; negative values are rejected."""
    if workers < 0:
        raise ValueError(f"workers must be >= 0, got {workers}")
    return workers or (os.cpu_count() or 1)


def value_many(
    jobs: Sequence[Job],
    workers: int = 1,
    tol: float = DEFAULT_TOL,
    max_iter: int = DEFAULT_MAX_ITER,
    chunks_per_worker: int = 4,
) -> list[Outcome]:
    """Value every job; results are in the same order as ``jobs``.

    Jobs are cut into contiguous chunks (a few per worker, to even out bonds of
    different lengths) so that quotes on the same bond tend to land in the same
    process and reuse its cached period table.
    """
    n_workers = resolve_workers(workers)
    if n_workers == 1 or len(jobs) < 2:
        return _run_chunk((jobs, tol, max_iter))
    n_chunks = min(len(jobs), n_workers * chunks_per_worker)
    size = -(-len(jobs) // n_chunks)  # ceiling division
    chunks = [(jobs[i:i + size], tol, max_iter) for i in range(0, len(jobs), size)]
    with ProcessPoolExecutor(max_workers=n_workers) as pool:
        out: list[Outcome] = []
        for part in pool.map(_run_chunk, chunks):
            out.extend(part)
    return out

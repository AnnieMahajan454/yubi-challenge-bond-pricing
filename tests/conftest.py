"""Hypothesis profiles.

dev (default): new random examples every run, to keep finding edge cases.
ci:            derandomized (a fixed seed per test) and no example database,
               so the Docker build runs exactly the same cases every time.

Select with the HYPOTHESIS_PROFILE environment variable (the Dockerfile sets ci).
"""

import os

from hypothesis import settings

settings.register_profile("dev")
settings.register_profile("ci", derandomize=True, database=None, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

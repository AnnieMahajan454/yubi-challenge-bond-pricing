# Base image pinned by digest as well as tag, so rebuilds use the same bytes.
FROM python:3.11.9-slim@sha256:8fb099199b9f2d70342674bd9dbccd3ed03a258f26bbd1d556822c6dfc60c317

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HYPOTHESIS_PROFILE=ci

WORKDIR /app

# Dependencies first (exact versions from the lockfile), so this layer is cached.
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-build-isolation --no-deps .

COPY tests ./tests
COPY data ./data

# The image only builds if the full test suite passes. HYPOTHESIS_PROFILE=ci makes
# the property tests use fixed seeds, so every build runs the same cases.
RUN python -m pytest -p no:cacheprovider

CMD ["bondpricer", "price", \
     "--bonds", "data/sample/bonds.csv", \
     "--market", "data/sample/market.csv", \
     "--holidays", "data/sample/holidays.csv", \
     "--curves", "data/sample/curves.csv"]

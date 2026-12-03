FROM python:3.11.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first (exact versions from the lockfile), so this layer is cached.
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --no-build-isolation --no-deps .

COPY tests ./tests
COPY data ./data

# The image only builds if the full test suite passes.
RUN python -m pytest -p no:cacheprovider

CMD ["bondpricer", "price", \
     "--bonds", "data/sample/bonds.csv", \
     "--market", "data/sample/market.csv", \
     "--holidays", "data/sample/holidays.csv"]

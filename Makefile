PY ?= python
IMAGE ?= bondpricer

.PHONY: install test run docker-build bench clean

install:
	$(PY) -m pip install -r requirements.lock
	$(PY) -m pip install --no-build-isolation --no-deps -e .

test:
	$(PY) -m pytest

# Builds the image (which runs the full test suite) and prices the sample data.
run: docker-build
	docker run --rm $(IMAGE)

docker-build:
	docker build -t $(IMAGE) .

bench:
	$(PY) benchmarks/bench.py

clean:
	rm -rf build dist .pytest_cache .hypothesis src/*.egg-info

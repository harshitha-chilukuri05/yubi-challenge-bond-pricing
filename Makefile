IMAGE ?= yieldforge
PORT  ?= 8000
PY    ?= python3

.PHONY: run demo test test-docker bench serve install clean

## One command: build container, price sample data, verify invariants, benchmark, serve UI on :8000
run:
	docker build -t $(IMAGE) .
	docker run --rm -p $(PORT):8000 $(IMAGE)

## Run the invariant/unit/property test-suite inside the container
test-docker:
	docker build -t $(IMAGE) .
	docker run --rm $(IMAGE) python -m pytest -q

## ----- local (no Docker) -----
install:
	$(PY) -m pip install -r requirements-dev.txt

demo:
	PYTHONPATH=src $(PY) -m bondengine.cli demo

test:
	$(PY) -m pytest -q

bench:
	PYTHONPATH=src $(PY) -m bondengine.cli bench --n 100000

serve:
	PYTHONPATH=src $(PY) -m bondengine.cli serve --port $(PORT)

clean:
	rm -rf out .pytest_cache .hypothesis

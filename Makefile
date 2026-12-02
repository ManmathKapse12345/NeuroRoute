# NeuroRoute tasks. Each recipe is a single command, so GNU make and mingw32-make (Windows) both run
# them. Activate backend/.venv first, or pass the interpreter: make test PY=backend/.venv/bin/python
PY ?= python
BASE_URL ?= http://localhost:8000

.PHONY: help install test lint format smoke api ui bench bench-estimate demo-check

help:
	@$(PY) -c "print('targets: install test lint format smoke api ui bench bench-estimate demo-check')"

install:
	cd backend && $(PY) -m pip install -r requirements-dev.txt

test:
	cd backend && $(PY) -m pytest -q

lint:
	$(PY) -m ruff check backend bench scripts examples && $(PY) -m ruff format --check backend bench scripts examples

format:
	$(PY) -m ruff check --fix backend bench scripts examples && $(PY) -m ruff format backend bench scripts examples

smoke:
	cd backend && $(PY) -m app.providers.smoke --tools

api:
	cd backend && $(PY) -m uvicorn app.main:app --reload

ui:
	cd frontend && npm run dev

# Benchmark (bench/run.py). bench-estimate makes no model calls. `make bench` replays every logged
# run from the cache with live calls refused (CACHE_MODE=read, the default); with
# CACHE_MODE=readwrite RUN=<run> [LIMIT=n] it runs that run's missing items, which spends credit.
CACHE_MODE ?= read
RUN ?= fixed_S_rag
LIMIT ?=

bench-estimate:
	$(PY) bench/run.py estimate

bench:
ifeq ($(CACHE_MODE),readwrite)
	$(PY) bench/run.py run $(RUN) $(if $(LIMIT),--limit $(LIMIT))
else
	$(PY) bench/run.py replay
endif

demo-check:
	$(PY) scripts/demo_check.py --base-url $(BASE_URL)

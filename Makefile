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

# Stubs until M2 builds bench/run.py. They fail on purpose so nothing pretends to have run.
bench-estimate:
	@$(PY) -c "import sys; sys.exit('bench-estimate arrives in M2 (bench/run.py)')"

bench:
	@$(PY) -c "import sys; sys.exit('bench arrives in M2 (bench/run.py); CACHE_MODE=read replays it')"

demo-check:
	$(PY) scripts/demo_check.py --base-url $(BASE_URL)

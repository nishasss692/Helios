.PHONY: setup test lint api web snapshot bench
setup:
	python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && cd frontend && npm install
test:
	python -m pytest -q
lint:
	ruff check .
api:
	uvicorn server.api.main:app --reload --port 8000
web:
	cd frontend && npm run dev
snapshot:   # Person A: build the frozen offline dataset
	python -m core.ingestion.snapshot --out data/snapshots/
bench:      # Person A: run the backtest benchmark
	python -m core.benchmarks.run --offline

# The API domain: FastAPI over the Silver timetables (ADR 0019).
# CI runs `make ci`; it needs no transformed data.

.PHONY: ci dev sync lint typecheck test

ci: sync lint typecheck test

# http://127.0.0.1:8000, reloading on changes.
dev:
	uv run uvicorn transit_api.main:app --reload --reload-dir transit_api --port 8000

sync:
	uv sync

lint: sync
	uv run ruff format --check .
	uv run ruff check .

typecheck: sync
	uv run pyright

test: sync
	uv run pytest

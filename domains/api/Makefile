# The API domain: FastAPI over the Silver timetables (ADR 0019).
# CI runs `make ci`; it needs no transformed data.

.PHONY: ci dev publish-data sync lint typecheck test

ci: sync lint typecheck test

# http://127.0.0.1:8000, reloading on changes.
dev:
	uv run uvicorn transit_api.main:app --reload --reload-dir transit_api --port 8000

# The public site's data set, from the local Silver (ADR 0020).
publish-data: sync
	uv run python -m transit_api.publish --config ../web/published.config.json \
		--out ../web/static/data/published

sync:
	uv sync

lint: sync
	uv run ruff format --check .
	uv run ruff check .

typecheck: sync
	uv run pyright

test: sync
	uv run pytest

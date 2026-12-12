# The web domain: a static SvelteKit site over data exported by ingestion.
# CI runs `make ci`; it needs no exported data.

.PHONY: ci dev install lint typecheck test build

ci: install lint typecheck test build

# Dev server on http://localhost:5173. Installs first only if the lockfile changed.
dev: node_modules
	npm run dev

node_modules: package-lock.json
	npm ci
	@touch node_modules

install:
	npm ci

lint:
	npm run lint

typecheck:
	npm run typecheck

test:
	npm run test

build:
	npm run build

# The web domain: a static SvelteKit site over data exported by ingestion.
# CI runs `make ci`; it needs no exported data.

.PHONY: ci dev install lint typecheck test build publish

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

# The public site (ADR 0020). It is built here because the data is here, from a tagged commit,
# and needs `vercel` on the PATH, logged in and linked to the project from this folder.
publish: node_modules
	@git describe --exact-match --tags HEAD >/dev/null 2>&1 || { echo "publish: tag this commit first"; exit 1; }
	@test -z "$$(git status --porcelain)" || { echo "publish: commit or stash your changes first"; exit 1; }
	@command -v vercel >/dev/null || { echo "publish: vercel is not on the PATH"; exit 1; }
	$(MAKE) -C ../api publish-data
	vercel pull --yes --environment=production
	vercel build --prod
	node scripts/check-deploy.mjs .vercel/output/static
	vercel deploy --prebuilt --prod

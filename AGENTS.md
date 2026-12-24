# AI-Assisted Engineering & Governance

This project is built using a combination of a human software architect/operator and multiple AI coding agents. To maintain codebase cleanliness, avoid architectural drift, and ensure high code quality, we adhere to the strict rules of engagement defined below.

## 1. Allowed AI Responsibilities

AI agents are encouraged to:

- Generate boilerplates, unit tests, and integrations matching established patterns.
- Refactor local modules to improve performance or code readability.
- Write initial system design overviews and markdown document scaffolds.
- Propose bugs/security patches and identify potential performance bottlenecks.

## 2. Disallowed AI Responsibilities

AI agents **must not**:

- Add new framework dependencies or libraries without human operator consent.
- Modify core database schemas or transactional flow logic without an approved Architecture Decision Record (ADR).
- Commit code directly to protected repository branches. All changes must go through pull requests with human approval.
- Delete, truncate, or bypass existing test suites to pass CI.

## 3. Human Review Checklist

The human operator evaluates all AI pull requests against the following criteria:

- **Architectural Match:** Does this follow the established monorepo patterns and packages?
- **Type Rigidity:** Are there any `any` types, loose coercions, or ignored TS errors?
- **Mock/Real Data separation:** Did the agent write robust unit/integration tests with real-like mocks instead of omitting tests?
- **Documentation Sync:** Did the agent update the relevant markdown files (e.g., APIs, ADRs) if any system contracts changed?

## 4. Definition of Done (DoD)

An implementation is considered complete if and only if:

1. **Types Compile:** `make -C domains/ingestion ci` passes the type gates: `cargo clippy` (Rust) and `pyright` (Python, blocking) report zero errors.
2. **Lint and Format Pass:** the same `make ci` runs `cargo fmt --check`, `cargo clippy`, and `ruff check` with zero issues.
3. **Tests Succeed:** `cargo test` and `pytest` pass. `make ci` is the single entry point CI uses per domain; run it from `domains/ingestion/`.
4. **Node packages:** if a Node/TypeScript package is added to a domain, its build, lint, format and test gates must be wired into that domain's `make ci` in the same PR.
5. **Docs Updated:** Architecture overlays, API references, or ADR logs are updated to match the changes.

## 5. Knowledge Sources

AI agents must consult the following documents before implementing significant changes:

- docs/architecture/adr/\*
- docs/design/\*
- docs/ai/skills/\*
- docs/ai/harnesses/\*
- docs/ai/context/\*
- Private planning notes (research direction, possible Phase 3 changes, parked ideas): <https://github.com/Shreyas-Agarwal/transit-intelligence-notes>. The repo is private; if it cannot be opened, carry on without it and do not guess its contents. Check it before roadmap or sprint planning. Nothing in it is committed scope until it appears in a sprint spec here.

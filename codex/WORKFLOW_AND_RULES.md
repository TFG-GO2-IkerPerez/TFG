# Workflow and rules

## Operating rules

- Work in small, reversible changes.
- Never revert changes that belong to someone else.
- Use `apply_patch` for manual edits.
- Prefer `rg` and targeted file reads over broad search noise.
- Keep generated docs short and operational.

## Git workflow

- Use a dual-remote setup when the private repo exists.
- The private repo is the working area.
- The official org repo is the shared and stable area.
- Promote only curated changes, not raw experimental history.

## Quality gates

- `pre-commit` must catch formatting and syntax issues early.
- `pre-push` should run fast checks only.
- CI should build Docker and run the lightweight test set.
- Hardware checks stay outside Windows and outside user docs.

## Documentation workflow

- Update `docs/status/` when the real state changes.
- Update `docs/usuario/` for manual blockers, tutorials, and operator steps.
- Update `codex/` after decisions, changes, or new pending work.


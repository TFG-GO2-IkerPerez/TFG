# Session bootstrap

Use this order when starting a new Codex session.

1. Check the repo state with `git status --short`.
2. Read `docs/status/CURRENT_STATUS.md`.
3. Read `codex/PENDING_AND_BLOCKERS.md`.
4. Read `codex/DECISIONS.md`.
5. Read `codex/WORKFLOW_AND_RULES.md`.
6. Read `docs/usuario/05_Bloqueos_actuales.md`.
7. Read `docs/usuario/07_Siguientes_pasos_y_tutoriales.md`.
8. If Docker is available, run `docker info` and `docker compose -f compose/compose.yaml config`.

## What to keep in mind

- Do not revert unrelated work.
- Keep `LOCAL` updated with the same decisions and status where it is being used as the private workspace.
- Put manual actions and user blockers only in `docs/usuario/`.
- Keep the official repo and the private repo conceptually separated.

## Fast resume commands

```powershell
git status --short
Get-Content docs\status\CURRENT_STATUS.md
Get-Content codex\PENDING_AND_BLOCKERS.md
```


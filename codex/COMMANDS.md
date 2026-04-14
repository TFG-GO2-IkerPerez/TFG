# Commands

## Status and validation

```powershell
git status --short
docker info
docker compose -f compose\compose.yaml config
.\\scripts\\validate_repo.ps1
```

## Fast repo operations

```powershell
make bootstrap
make build
make test
make sim-up
make voice-up
make hw-up
make down
```

## Dual remote setup

```bash
git remote rename origin oficial
git remote add origin <PRIVATE_REPO_URL>
git push origin feat/mi-rama
git push oficial HEAD:promote/mi-rama
```

## Useful reads

- `docs/status/CURRENT_STATUS.md`
- `docs/usuario/05_Bloqueos_actuales.md`
- `codex/PENDING_AND_BLOCKERS.md`


#!/usr/bin/env bash
set -euo pipefail

repository="${1:-TFG-GO2-IkerPerez/TFG}"
head_branch="${2:-promote/bootstrap-docker-migration}"
base_branch="${3:-integration}"
draft_flag="${4:-}"

if ! command -v gh >/dev/null 2>&1; then
  echo "GitHub CLI 'gh' no esta instalado. Instala GitHub CLI y ejecuta gh auth login." >&2
  exit 1
fi

body="$(cat <<'MARKDOWN'
## Resumen

- migra el repo oficial a layout `ros2_ws`
- anade Docker, Compose, CI, GHCR y validaciones
- fija contratos ROS 2 iniciales y mocks
- deja WSL/Jazzy fuera del snapshot oficial compartido

## Evidencia local

- `pre-commit run --all-files`
- `python tools/pre_push_check.py`
- `scripts/validate_repo.ps1`

## Pendiente tras merge

- aplicar branch protection
- validar publicacion GHCR desde `integration`
- preparar Ubuntu 22.04 nativo para `hw`
MARKDOWN
)"

args=(
  pr create
  --repo "$repository"
  --base "$base_branch"
  --head "$head_branch"
  --title "Bootstrap Docker, ROS 2 Humble y CI"
  --body "$body"
)

if [[ "$draft_flag" == "--draft" ]]; then
  args+=(--draft)
fi

gh "${args[@]}"

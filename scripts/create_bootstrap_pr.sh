#!/usr/bin/env bash
set -euo pipefail

repository="${1:-TFG-GO2-IkerPerez/TFG}"
head_branch="${2:-promote/bootstrap-docker-migration}"
base_branch="${3:-integration}"
draft_flag="${4:-}"

resolve_gh() {
  if command -v gh >/dev/null 2>&1; then
    command -v gh
    return 0
  fi
  if [[ -x "/c/Program Files/GitHub CLI/gh.exe" ]]; then
    echo "/c/Program Files/GitHub CLI/gh.exe"
    return 0
  fi
  if [[ -x "/mnt/c/Program Files/GitHub CLI/gh.exe" ]]; then
    echo "/mnt/c/Program Files/GitHub CLI/gh.exe"
    return 0
  fi
  return 1
}

if ! gh_bin="$(resolve_gh)"; then
  echo "GitHub CLI 'gh' no esta instalado ni accesible. Instala GitHub CLI o anadelo al PATH." >&2
  exit 1
fi

if ! "$gh_bin" auth status >/dev/null 2>&1; then
  echo "GitHub CLI esta instalado pero no autenticado. Ejecuta: gh auth login" >&2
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

"$gh_bin" "${args[@]}"

#!/usr/bin/env bash
set -euo pipefail

repository="${1:-TFG-GO2-IkerPerez/TFG}"
mode="${2:-dry-run}"
branches=("main" "integration")

if ! command -v gh >/dev/null 2>&1; then
  echo "GitHub CLI 'gh' no esta instalado." >&2
  echo "Instala GitHub CLI y autentica: gh auth login" >&2
  exit 1
fi

run() {
  echo "+ gh $*"
  if [[ "$mode" == "apply" ]]; then
    gh "$@"
  fi
}

echo "Configuracion objetivo para ${repository}"
echo "Modo ${mode}. Usa: ./scripts/configure_github_repo.sh ${repository} apply"

run repo edit "$repository" \
  --enable-issues=true \
  --enable-projects=true \
  --enable-wiki=false \
  --delete-branch-on-merge=true \
  --enable-auto-merge=false \
  --allow-merge-commit=false \
  --allow-rebase-merge=false \
  --allow-squash-merge=true

labels=(
  "bug|d73a4a|Fallo reproducible"
  "feature|a2eeef|Nueva funcionalidad o contrato"
  "chore|cfd3d7|Mantenimiento tecnico"
  "docker|0e8a16|Docker, Compose o GHCR"
  "ros2|1d76db|ROS 2, interfaces o nodos"
  "docs|0075ca|Documentacion"
  "blocked|b60205|Bloqueado por accion externa"
)

for item in "${labels[@]}"; do
  IFS="|" read -r name color description <<<"$item"
  run label create "$name" \
    --repo "$repository" \
    --color "$color" \
    --description "$description" \
    --force
done

for branch in "${branches[@]}"; do
  body="$(mktemp)"
  cat >"$body" <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["validate"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "dismiss_stale_reviews": true,
    "require_code_owner_reviews": false,
    "required_approving_review_count": 1
  },
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
  run api \
    --method PUT \
    -H "Accept: application/vnd.github+json" \
    "/repos/${repository}/branches/${branch}/protection" \
    --input "$body"
  rm -f "$body"
done

#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

live_models=0
prepared_model_started=0
for arg in "$@"; do
  if [[ "$arg" == "--live-models" ]]; then
    live_models=1
    break
  fi
done
if [[ "$live_models" == "1" ]]; then
  if [[ -f "$repo_root/.env" ]]; then
    set -a
    # shellcheck disable=SC1091
    source "$repo_root/.env"
    set +a
  fi
  # shellcheck disable=SC1091
  source "$repo_root/scripts/source_prepared_semantic_env.sh"
  if [[ "${TFG_SEMANTIC_LOCAL_AUTOSTART:-0}" =~ ^(1|true|yes)$ ]]; then
    if "$repo_root/scripts/start_local_semantic_model.sh" --quiet >/dev/null; then
      prepared_model_started=1
    else
      echo "[WARN] No se pudo precargar el modelo local; se medira el fallback disponible." >&2
    fi
  fi
fi

cleanup() {
  if [[ "$prepared_model_started" == "1" ]]; then
    "$repo_root/scripts/stop_local_semantic_model.sh" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

python_bin="${PYTHON:-python3}"
if [[ -x "$repo_root/.venv/bin/python" && -z "${PYTHON:-}" ]]; then
  python_bin="$repo_root/.venv/bin/python"
fi

"$python_bin" "$repo_root/tools/benchmark_semantic_interpreters.py" "$@"

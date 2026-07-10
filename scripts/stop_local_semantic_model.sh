#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
source "$repo_root/scripts/source_prepared_semantic_env.sh"

model="${VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_MODEL:-}"
if [[ -z "$model" ]]; then
  echo "[SKIP] No hay modelo semantico local preparado."
  exit 0
fi
if ! command -v ollama >/dev/null 2>&1; then
  echo "[SKIP] ollama no esta disponible; no hay proceso propio que detener."
  exit 0
fi

if ollama stop "$model" >/dev/null 2>&1; then
  echo "[PASS] Modelo semantico local descargado de VRAM: $model"
else
  echo "[SKIP] Modelo semantico local no estaba cargado: $model"
fi

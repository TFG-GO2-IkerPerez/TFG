#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv_dir="$repo_root/.deps/agent-tools-venv"
install_turbovec="${TFG_INSTALL_TURBOVEC:-false}"
build_index="false"
include_private="false"
index_output="${TFG_AGENT_CONTEXT_INDEX:-$repo_root/var/agent_context/latest}"

usage() {
  cat <<EOF
Uso:
  ./scripts/prepare_agent_toolchain.sh [opciones]

Opciones:
  --install-turbovec    Instala numpy+turbovec en .deps/agent-tools-venv.
  --build-index         Construye indice de contexto del repo.
  --include-private     Incluye privado/ en el indice. Solo local, ignorado por Git.
  --index-output DIR    Destino del indice. Default var/agent_context/latest.
  -h, --help            Muestra ayuda.

Contrato:
  - Toolchain offline para agentes; no modifica runtime ROS.
  - No guarda secretos.
  - No versiona indices: var/agent_context esta ignorado.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install-turbovec) install_turbovec="true"; shift ;;
    --build-index) build_index="true"; shift ;;
    --include-private) include_private="true"; shift ;;
    --index-output)
      [[ $# -ge 2 ]] || { echo "Falta valor para --index-output" >&2; exit 2; }
      index_output="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Opcion no soportada: $1" >&2; usage >&2; exit 2 ;;
  esac
done

cd "$repo_root"
python3 -m venv "$venv_dir"
# shellcheck disable=SC1091
source "$venv_dir/bin/activate"
python -m pip install --upgrade pip wheel >/dev/null

if [[ "$install_turbovec" == "true" ]]; then
  python -m pip install numpy turbovec
fi

if [[ "$build_index" == "true" ]]; then
  args=(build --repo "$repo_root" --output "$index_output")
  if [[ "$include_private" == "true" ]]; then
    args+=(--include-private)
  fi
  if python - <<'PY'
try:
    import turbovec  # noqa: F401
    import numpy  # noqa: F401
except Exception:
    raise SystemExit(1)
PY
  then
    args+=(--try-turbovec)
  fi
  python tools/build_agent_context_index.py "${args[@]}"
  python tools/build_agent_context_index.py search --index "$index_output" --query "migracion portatil nuevo docker cache codegraph" -k 5 || true
fi

cat <<EOF
[PASS] Toolchain agente preparado
Venv: $venv_dir
Indice: $index_output

Uso:
  source "$venv_dir/bin/activate"
  python tools/build_agent_context_index.py build --output "$index_output" --include-private --try-turbovec
  python tools/build_agent_context_index.py search --index "$index_output" --query "scan-first lab_discovery" -k 8
EOF

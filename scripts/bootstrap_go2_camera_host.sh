#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Uso:
  ./scripts/bootstrap_go2_camera_host.sh

Prepara en el host Ubuntu el entorno Python y las dependencias necesarias para
la camara frontal del Go2. No instala software ni ejecuta comandos en el robot.

Opciones:
  -h, --help    Muestra esta ayuda sin modificar el entorno.
EOF
}

if (( $# > 0 )); then
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Argumento no reconocido: %s\n\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
fi

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="$repo_root/.venv/bin/python"

# shellcheck disable=SC1091
source "$repo_root/scripts/lib/bootstrap_common.sh"
prepare_log_dir "$repo_root/var/bootstrap_logs"

ensure_venv() {
  if [[ -x "$python_bin" ]]; then
    pass ".venv lista: $python_bin"
    return 0
  fi

  if ! command -v python3 >/dev/null 2>&1; then
    fail "python3 no esta disponible en el host."
    return 1
  fi

  phase "Creando .venv para la pila de camara Go2"
  python3 -m venv "$repo_root/.venv"
  pass ".venv creada en $repo_root/.venv"
}

ensure_unitree_deps() {
  local sdk_path="$repo_root/.deps/unitree/unitree_sdk2_python"
  if [[ -d "$sdk_path" ]]; then
    pass "Dependencia Unitree presente: $sdk_path"
    return 0
  fi

  if ! command -v vcs >/dev/null 2>&1; then
    fail "No existe vcs y faltan las dependencias Unitree en .deps/unitree."
    return 1
  fi

  run_step "bootstrap_deps" "$repo_root/scripts/bootstrap_deps.sh"
}

phase "Bootstrap host de camara Go2"
ensure_venv
ensure_unitree_deps

run_step "pip_go2_camera_host_base" \
  "$python_bin" -m pip install -q --upgrade pip setuptools wheel
run_step "pip_go2_camera_runtime" \
  "$python_bin" -m pip install -q numpy opencv-python 'cyclonedds==0.10.2'
run_step "pip_go2_camera_unitree_sdk2py" \
  "$python_bin" -m pip install -q -e "$repo_root/.deps/unitree/unitree_sdk2_python"
run_step "go2_front_camera_selftest" \
  bash -lc "cd '$repo_root' && source ./scripts/source_unitree_go2_env.sh && '$python_bin' ./tools/go2_front_camera_bridge.py --self-test"

phase "Bootstrap host de camara Go2 completado"
cat <<EOF
Listo para ejecutar solo desde el host Ubuntu:
- ./scripts/go2_front_camera_bridge.sh --once --snapshot ./var/go2_camera/primera.jpg
- ./scripts/go2_front_camera_rviz.sh --interface enp2s0

Este bootstrap no instala nada en el robot.
EOF

write_summary_files "$repo_root/var/host_audit/latest" "go2_camera_host_summary"
bootstrap_exit_code
exit $?

#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
installer="$repo_root/scripts/install_v2_visualizacion_desktop.sh"
control_center_desktop_launcher="$repo_root/scripts/tfg_control_center_desktop.sh"
desktop_root="${XDG_DESKTOP_DIR:-}"
if [[ -z "$desktop_root" ]] && command -v xdg-user-dir >/dev/null 2>&1; then
  desktop_root="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
fi
desktop_root="${desktop_root:-$HOME/Desktop}"
bin_dir="$HOME/.local/bin/tfg-v2"
app_dir="$HOME/.local/share/applications"
install_first="no"
check_installed="auto"

usage() {
  cat <<'EOF'
Uso:
  ./scripts/smoke_v2_desktop_launchers.sh [--install] [--installed]

Opciones:
  --install     Reinstala los iconos V2 y valida los ficheros generados.
  --installed   Valida los ficheros ya instalados; falla si faltan.

Sin opciones valida la fuente versionada del instalador y, si los iconos ya
existen en el escritorio, valida tambien los ficheros instalados.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install)
      install_first="yes"
      check_installed="yes"
      shift
      ;;
    --installed)
      check_installed="yes"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Argumento no reconocido: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

scripts=(
  "00-centro-control.sh"
  "00-lanzar-demo-voz-nav2.sh"
  "01-abrir-panel-voz.sh"
  "02-abrir-rviz-demo.sh"
  "03-abrir-gazebo-cliente.sh"
  "04-abrir-visualizadores.sh"
  "05-parada-extrema.sh"
  "06-smoke-movimiento.sh"
  "07-smoke-contrato-visual.sh"
  "08-smoke-stress.sh"
  "09-smoke-catalogo-acciones.sh"
  "10-smoke-mundo-semantico.sh"
  "11-abrir-logs.sh"
  "12-estado-ros-demo.sh"
  "13-parar-demo.sh"
  "14-regenerar-mundo-mapa.sh"
  "15-abrir-mapas.sh"
  "16-abrir-mundo-gazebo.sh"
  "17-lanzar-demo-tecnica-mock.sh"
  "18-go2-lab-voz-segura.sh"
  "19-go2-lab-marcadores.sh"
  "20-go2-lab-stop.sh"
  "21-go2-static-readiness.sh"
  "22-elegir-escenario-simulacion.sh"
  "25-smoke-seguridad-nav2.sh"
  "26-benchmark-comprension-hri.sh"
)

entries=(
  "V2 00 Centro de Control.desktop|00-centro-control.sh"
  "V2 23 Demo voz real avanzada.desktop|00-lanzar-demo-voz-nav2.sh"
  "V2 24 Panel HRI avanzado.desktop|01-abrir-panel-voz.sh"
  "V2 02 Abrir RViz demo.desktop|02-abrir-rviz-demo.sh"
  "V2 03 Abrir Gazebo cliente.desktop|03-abrir-gazebo-cliente.sh"
  "V2 04 Abrir visualizadores.desktop|04-abrir-visualizadores.sh"
  "V2 05 PARADA SOFTWARE.desktop|05-parada-extrema.sh"
  "V2 06 Smoke movimiento.desktop|06-smoke-movimiento.sh"
  "V2 07 Smoke contrato visual.desktop|07-smoke-contrato-visual.sh"
  "V2 08 Smoke stress seguridad.desktop|08-smoke-stress.sh"
  "V2 25 Smoke seguridad Nav2.desktop|25-smoke-seguridad-nav2.sh"
  "V2 26 Benchmark comprension HRI.desktop|26-benchmark-comprension-hri.sh"
  "V2 09 Smoke catalogo acciones.desktop|09-smoke-catalogo-acciones.sh"
  "V2 10 Smoke mundo semantico.desktop|10-smoke-mundo-semantico.sh"
  "V2 11 Abrir logs.desktop|11-abrir-logs.sh"
  "V2 12 Estado ROS demo.desktop|12-estado-ros-demo.sh"
  "V2 13 Parar demo.desktop|13-parar-demo.sh"
  "V2 14 Regenerar mundo y mapa.desktop|14-regenerar-mundo-mapa.sh"
  "V2 15 Abrir mapas generados.desktop|15-abrir-mapas.sh"
  "V2 16 Abrir mundo Gazebo.desktop|16-abrir-mundo-gazebo.sh"
  "V2 17 Lanzar demo tecnica sin micro.desktop|17-lanzar-demo-tecnica-mock.sh"
  "V2 18 Go2 Lab Voz Segura.desktop|18-go2-lab-voz-segura.sh"
  "V2 19 Go2 Assets laboratorio.desktop|19-go2-lab-marcadores.sh"
  "V2 20 Go2 Lab STOP.desktop|20-go2-lab-stop.sh"
  "V2 21 Go2 Static Readiness.desktop|21-go2-static-readiness.sh"
  "V2 22 Elegir escenario simulacion.desktop|22-elegir-escenario-simulacion.sh"
)

failures=()

fail() {
  failures+=("$1")
}

assert_source_contains() {
  local needle="$1"
  if ! grep -Fq -- "$needle" "$installer"; then
    fail "installer no contiene: $needle"
  fi
}

validate_source() {
  if [[ ! -x "$installer" ]]; then
    fail "instalador no ejecutable: $installer"
  fi
  assert_source_contains 'write_entry "V2 00 Centro de Control.desktop"'
  assert_source_contains 'tfg_control_center_desktop.sh'
  assert_source_contains '"$repo_root/scripts/tfg_control_center_desktop.sh"'
  assert_source_contains './scripts/source_active_simulation_env.sh'
  assert_source_contains 'TFG_DESKTOP_REPO_ROOT="${TFG_REPO_ROOT:-'
  if [[ ! -x "$control_center_desktop_launcher" ]]; then
    fail "launcher canonico de escritorio no ejecutable: $control_center_desktop_launcher"
  fi
  for needle in \
    './scripts/tfg_control_center.sh' \
    'launcher_repo_root=' \
    'env -i' \
    'TFG_DESKTOP_REPO_ROOT=$repo_root' \
    'TFG_CONTROL_CENTER_HOST=127.0.0.1' \
    'TFG_CONTROL_CENTER_PORT=8010' \
    'TFG_TARGET_MODE=SIMULATION' \
    '--start-simulation' \
    'discover_gnome_session_environment' \
    'wayland_display_is_safe' \
    'gnome-terminal --wait' \
    'Pulsa Enter para cerrar esta terminal'; do
    if ! grep -Fq -- "$needle" "$control_center_desktop_launcher"; then
      fail "launcher canonico de escritorio no contiene: $needle"
    fi
  done
  if grep -Fq -- '--dev-reload' "$control_center_desktop_launcher"; then
    fail "launcher canonico de escritorio no debe activar dev reload"
  fi
  if grep -Fq -- 'start-real-safe' "$control_center_desktop_launcher"; then
    fail "launcher canonico de escritorio no debe activar modo real"
  fi
  for needle in \
    'stop_existing_control_center' \
    'acquire_instance_lock' \
    'control_center.app:create_app' \
    'kill -TERM -- "-$server_pid"' \
    '/control'; do
    if ! grep -Fq "$needle" "$repo_root/scripts/tfg_control_center.sh"; then
      fail "entrypoint canonico no garantiza lifecycle/control URL: $needle"
    fi
  done
  assert_source_contains 'benchmark_semantic_interpreters.sh'
  assert_source_contains 'Seleccion [1-6, default 5]'
  assert_source_contains 'case "${choice:-5}"'
  assert_source_contains 'go2_lab_static_readiness.sh --no-preflight --no-open-ufw --no-ping --no-probe'
  assert_source_contains 'go2_lab_day.sh session --backend "${TFG_GO2_LAB_VOICE_BACKEND:-whisper}"'
  assert_source_contains './scripts/tfg_emergency_stop.sh'
  assert_source_contains 'La parada software no quedo plenamente confirmada'
  if grep -Fq 'cd "$HOME/TFG/TFG"' "$installer"; then
    fail "installer contiene cd hardcodeado a HOME/TFG/TFG"
  fi
  for script in "${scripts[@]}"; do
    assert_source_contains "write_script \"$script\""
  done
  local entry script
  for pair in "${entries[@]}"; do
    IFS='|' read -r entry script <<<"$pair"
    assert_source_contains "write_entry \"$entry\""
    assert_source_contains "\$bin_dir/$script"
  done
}

contains_stale_path() {
  local file="$1"
  grep -Eq 'C:\\|/mnt/c|/media/tfgold/USBIKER|TFG_MIGRATION|/home/iker|/home/ubuntu' "$file"
}

desktop_file_for_entry() {
  local file="$1"
  printf '%s/tfg-v2-%s\n' "$app_dir" "${file// /-}"
}

validate_installed() {
  local script entry app_file desktop_file exec_line
  local install_manifest="$bin_dir/.install-manifest.sha256"
  if [[ ! -f "$install_manifest" ]]; then
    fail "manifiesto de integridad ausente: $install_manifest"
  elif ! sha256sum --quiet -c "$install_manifest" >/dev/null 2>&1; then
    fail "launchers instalados divergen de la fuente o fueron modificados: $install_manifest"
  fi
  for script in "${scripts[@]}"; do
    if [[ ! -x "$bin_dir/$script" ]]; then
      fail "wrapper ausente o no ejecutable: $bin_dir/$script"
      continue
    fi
    if [[ "$script" != "01-abrir-panel-voz.sh" ]]; then
      grep -Fq 'TFG_DESKTOP_REPO_ROOT="${TFG_REPO_ROOT:-' "$bin_dir/$script" \
        || fail "wrapper no declara TFG_DESKTOP_REPO_ROOT: $bin_dir/$script"
    fi
    if contains_stale_path "$bin_dir/$script"; then
      fail "wrapper contiene ruta obsoleta: $bin_dir/$script"
    fi
  done
  for pair in "${entries[@]}"; do
    IFS='|' read -r entry script <<<"$pair"
    desktop_file="$desktop_root/$entry"
    app_file="$(desktop_file_for_entry "$entry")"
    exec_line="Exec=\"$bin_dir/$script\""
    for file in "$desktop_file" "$app_file"; do
      if [[ ! -x "$file" ]]; then
        fail "desktop ausente o no ejecutable: $file"
        continue
      fi
      if ! grep -Fxq "$exec_line" "$file"; then
        fail "desktop Exec inesperado en $file; esperado $exec_line"
      fi
      if ! grep -Fxq 'Terminal=false' "$file"; then
        fail "desktop debe delegar la terminal al wrapper: $file"
      fi
      if ! grep -Fxq 'StartupNotify=true' "$file"; then
        fail "desktop no solicita feedback de arranque: $file"
      fi
      if contains_stale_path "$file"; then
        fail "desktop contiene ruta obsoleta: $file"
      fi
      if command -v desktop-file-validate >/dev/null 2>&1; then
        desktop-file-validate "$file" >/dev/null 2>&1 || fail "desktop-file-validate fallo: $file"
      fi
    done
  done
  if ! grep -Fq 'tfg_control_center_desktop.sh' "$bin_dir/00-centro-control.sh"; then
    fail "launcher V2 00 instalado no delega al wrapper canonico: $bin_dir/00-centro-control.sh"
  fi
  if ! grep -Fq 'Seleccion [1-6, default 5]' "$bin_dir/22-elegir-escenario-simulacion.sh"; then
    fail "selector instalado no usa lab_discovery como default: $bin_dir/22-elegir-escenario-simulacion.sh"
  fi
  if ! grep -Fq 'case "${choice:-5}"' "$bin_dir/22-elegir-escenario-simulacion.sh"; then
    fail "selector instalado no resuelve Enter a lab_discovery: $bin_dir/22-elegir-escenario-simulacion.sh"
  fi
  if ! grep -Fq 'go2_lab_static_readiness.sh --no-preflight --no-open-ufw --no-ping --no-probe' "$bin_dir/21-go2-static-readiness.sh"; then
    fail "launcher V2 21 instalado puede modificar red o sondear el robot: $bin_dir/21-go2-static-readiness.sh"
  fi
  if ! grep -Fq 'go2_lab_day.sh session --backend "${TFG_GO2_LAB_VOICE_BACKEND:-whisper}"' "$bin_dir/18-go2-lab-voz-segura.sh"; then
    fail "launcher V2 18 instalado no usa la sesion Go2 con gates: $bin_dir/18-go2-lab-voz-segura.sh"
  fi
  if grep -Fq -- '--confirm-readonly' "$bin_dir/18-go2-lab-voz-segura.sh"; then
    fail "launcher V2 18 instalado omite la confirmacion humana: $bin_dir/18-go2-lab-voz-segura.sh"
  fi
}

validate_source

if [[ "$install_first" == "yes" ]]; then
  "$installer"
fi

if [[ "$check_installed" == "yes" ]]; then
  validate_installed
elif [[ -x "$bin_dir/00-centro-control.sh" && -f "$desktop_root/V2 00 Centro de Control.desktop" ]]; then
  validate_installed
else
  echo "[INFO] Iconos V2 no instalados en este usuario; fuente versionada validada."
  echo "[INFO] Para instalar y validar: ./scripts/smoke_v2_desktop_launchers.sh --install"
fi

if ((${#failures[@]} > 0)); then
  printf '[FAIL] Smoke launchers V2 encontro %d problema(s):\n' "${#failures[@]}" >&2
  printf ' - %s\n' "${failures[@]}" >&2
  exit 1
fi

echo "[PASS] Launchers V2 coherentes."

#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
desktop_root="${XDG_DESKTOP_DIR:-}"
if [[ -z "$desktop_root" ]] && command -v xdg-user-dir >/dev/null 2>&1; then
  desktop_root="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
fi
desktop_root="${desktop_root:-$HOME/Desktop}"
target_dir="$desktop_root/V2 visualizacion"
bin_dir="$target_dir/bin"

mkdir -p "$bin_dir"

terminal_launcher='run_in_terminal() {
  local command="$1"
  if [[ -n "${TERMINAL:-}" ]]; then
    exec "$TERMINAL" -e bash -lc "$command"
  fi
  if command -v gnome-terminal >/dev/null 2>&1; then
    exec gnome-terminal -- bash -lc "$command"
  fi
  if command -v x-terminal-emulator >/dev/null 2>&1; then
    exec x-terminal-emulator -e bash -lc "$command"
  fi
  exec bash -lc "$command"
}'

write_script() {
  local name="$1"
  local body="$2"
  local path="$bin_dir/$name"
  printf '%s\n' "$body" >"$path"
  chmod +x "$path"
}

write_entry() {
  local file="$1"
  local name="$2"
  local comment="$3"
  local exec_path="$4"
  local icon="$5"
  local target="$target_dir/$file"
  cat >"$target" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec="$exec_path"
Icon=$icon
Terminal=false
StartupNotify=true
Categories=Development;Science;Robotics;
EOF
  chmod +x "$target"
  gio set "$target" metadata::trusted true >/dev/null 2>&1 || true
}

write_script "00-lanzar-demo-voz-nav2.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/run_voice_nav2_demo.sh --backend "${TFG_VOICE_DEMO_BACKEND:-whisper}"; echo; echo "Demo lanzada. Si quieres cerrar todo usa 03 Parar demo."; exec bash'"'"''

write_script "01-abrir-panel-voz.sh" '#!/usr/bin/env bash
xdg-open http://127.0.0.1:8000/demo >/dev/null 2>&1 || true'

write_script "02-smoke-movimiento.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_voice_nav2_motion.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "03-parar-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/stop_voice_nav2_demo.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "04-abrir-logs.sh" '#!/usr/bin/env bash
xdg-open "$HOME/TFG/TFG/var/voice_nav2_demo/latest" >/dev/null 2>&1 || true'

write_script "05-estado-ros-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; source /opt/ros/humble/setup.bash; export ROS_LOCALHOST_ONLY=1; export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp; if [[ -f var/voice_nav2_demo/latest/cyclonedds-local.xml ]]; then export CYCLONEDDS_URI="file://$PWD/var/voice_nav2_demo/latest/cyclonedds-local.xml"; fi; echo "Servicios HRI:"; ros2 service list | grep -E "^/hri/submit_high_level_command$|^/navigate_to_pose$" || true; echo; echo "Topicos visuales:"; ros2 topic list | grep -E "^/cmd_vel$|^/map$|^/odom$|^/tf$|^/scan$|^/tfg/sim_demo/status$" || true; echo; echo "Estado adaptador:"; timeout 8 ros2 topic echo --once /tfg/sim_demo/status || true; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_entry "00 Lanzar demo Voz Nav2.desktop" "00 Lanzar demo Voz Nav2" "Arranca panel, Gazebo, RViz2, Nav2 y adaptador HRI" "$bin_dir/00-lanzar-demo-voz-nav2.sh" audio-input-microphone
write_entry "01 Abrir panel voz.desktop" "01 Abrir panel voz" "Abre http://127.0.0.1:8000/demo" "$bin_dir/01-abrir-panel-voz.sh" web-browser
write_entry "02 Smoke movimiento.desktop" "02 Smoke movimiento" "Comprueba que una orden mueve /odom" "$bin_dir/02-smoke-movimiento.sh" utilities-system-monitor
write_entry "03 Parar demo.desktop" "03 Parar demo" "Para Docker, Gazebo, RViz2, Nav2 y adaptador" "$bin_dir/03-parar-demo.sh" process-stop
write_entry "04 Abrir logs.desktop" "04 Abrir logs" "Abre la carpeta de logs de la ultima demo" "$bin_dir/04-abrir-logs.sh" folder
write_entry "05 Estado ROS demo.desktop" "05 Estado ROS demo" "Lista servicios, topicos y estado HRI" "$bin_dir/05-estado-ros-demo.sh" utilities-terminal

cat >"$target_dir/README_USO.txt" <<'EOF'
V2 visualizacion - demo voz + simulacion

Orden recomendado:

1. Doble click en "00 Lanzar demo Voz Nav2".
2. Espera a ver "[PASS] Demo lista" en la terminal.
3. Si el navegador no se abre solo, usa "01 Abrir panel voz".
4. Para verificar que todo mueve de verdad, usa "02 Smoke movimiento".
5. Para cerrar todo, usa "03 Parar demo".

Notas:

- No empieces a probar hasta que el lanzador diga "[PASS] Demo lista".
- El lanzador valida /odom y /cmd_vel antes de declarar lista la demo.
- Si GNOME muestra "Untrusted application launcher", click derecho sobre el icono y "Allow Launching".
- Los logs quedan en ~/TFG/TFG/var/voice_nav2_demo/latest.
- El panel principal es http://127.0.0.1:8000/demo.
EOF

gio set "$target_dir" metadata::nautilus-icon-view-sort-by name >/dev/null 2>&1 || true

cat <<EOF
[PASS] Carpeta V2 visualizacion preparada.
Ruta: $target_dir
Lanzador principal: $target_dir/00 Lanzar demo Voz Nav2.desktop
EOF

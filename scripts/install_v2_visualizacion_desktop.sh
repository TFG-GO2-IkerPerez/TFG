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
rm -f "$target_dir"/*.desktop "$target_dir/README_USO.txt" "$bin_dir"/*.sh
legacy_root_entries=(
  tfg-ros-shell.desktop
  tfg-doctor.desktop
  tfg-rviz.desktop
  tfg-gazebo.desktop
  tfg-nav2-gui.desktop
  tfg-nav2-slam-gui.desktop
  tfg-voice-nav2-demo.desktop
  tfg-stop-voice-nav2-demo.desktop
  tfg-moveit.desktop
  tfg-moveit-panda.desktop
  tfg-rqt.desktop
  tfg-aruco-markers.desktop
  tfg-aruco-camera.desktop
  tfg-aruco-topic.desktop
  tfg-lab-dds.desktop
  tfg-go2-ethernet.desktop
  tfg-go2-ros-shell.desktop
  tfg-go2-probe.desktop
  tfg-go2-rviz-observability.desktop
  tfg-go2-rqt-observability.desktop
  rviz-bueno-camara.desktop
)
for legacy_entry in "${legacy_root_entries[@]}"; do
  rm -f "$desktop_root/$legacy_entry"
done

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
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/run_voice_nav2_demo.sh --backend "${TFG_VOICE_DEMO_BACKEND:-whisper}"; echo; echo "Demo lanzada. Si quieres cortar movimiento usa 05 PARADA EXTREMA; para cerrar todo usa 13 Parar demo."; exec bash'"'"''

write_script "01-abrir-panel-voz.sh" '#!/usr/bin/env bash
xdg-open http://127.0.0.1:8000/demo >/dev/null 2>&1 || true'

write_script "02-abrir-rviz-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_ros_env.sh; export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"; export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"; export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp; unset ROS2CLI_NO_DAEMON; if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"; else unset CYCLONEDDS_URI; fi; rviz_config="$PWD/config/rviz/voice_nav2_sim_demo.rviz"; rviz_software="$PWD/config/rviz/voice_nav2_sim_demo_software.rviz"; if [[ "${TFG_RVIZ_FORCE_FULL:-0}" != "1" && -f "$rviz_software" ]] && command -v glxinfo >/dev/null 2>&1 && glxinfo -B 2>/dev/null | grep -qiE "llvmpipe|software rasterizer"; then rviz_config="$rviz_software"; echo "[WARN] llvmpipe detectado: RViz usa perfil software estable."; fi; echo "[TFG] Abriendo RViz: $rviz_config"; exec rviz2 -d "$rviz_config" --ros-args -p use_sim_time:=true'"'"''

write_script "03-abrir-gazebo-cliente.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_ros_env.sh; export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"; export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"; export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp; export GAZEBO_MODEL_DATABASE_URI=""; echo "[TFG] Abriendo cliente Gazebo contra gzserver existente..."; exec gzclient'"'"''

write_script "04-abrir-visualizadores.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_ros_env.sh; export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"; export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"; export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp; export GAZEBO_MODEL_DATABASE_URI=""; unset ROS2CLI_NO_DAEMON; if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"; else unset CYCLONEDDS_URI; fi; mkdir -p "$PWD/var/voice_nav2_demo"; rviz_config="$PWD/config/rviz/voice_nav2_sim_demo.rviz"; rviz_software="$PWD/config/rviz/voice_nav2_sim_demo_software.rviz"; if [[ "${TFG_RVIZ_FORCE_FULL:-0}" != "1" && -f "$rviz_software" ]] && command -v glxinfo >/dev/null 2>&1 && glxinfo -B 2>/dev/null | grep -qiE "llvmpipe|software rasterizer"; then rviz_config="$rviz_software"; fi; nohup gzclient > "$PWD/var/voice_nav2_demo/manual_gzclient.log" 2>&1 & nohup rviz2 -d "$rviz_config" --ros-args -p use_sim_time:=true > "$PWD/var/voice_nav2_demo/manual_rviz2.log" 2>&1 & echo "[PASS] Visualizadores solicitados."; echo "RViz: $rviz_config"; echo "Logs: var/voice_nav2_demo/manual_*.log"; echo; read -rp "Pulsa Enter para cerrar esta terminal..." _'"'"''

write_script "05-parada-extrema.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/emergency_stop_sim.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "06-smoke-movimiento.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_voice_nav2_motion.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "07-smoke-contrato-visual.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_voice_nav2_contract.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "08-smoke-stress.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_voice_nav2_stress.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "09-smoke-catalogo-acciones.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_voice_nav2_action_catalog.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "10-smoke-mundo-semantico.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_tfg_semantic_world.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "11-abrir-logs.sh" '#!/usr/bin/env bash
xdg-open "$HOME/TFG/TFG/var/voice_nav2_demo/latest" >/dev/null 2>&1 || true'

write_script "12-estado-ros-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; source /opt/ros/humble/setup.bash; export ROS_LOCALHOST_ONLY="${TFG_SIM_ROS_LOCALHOST_ONLY:-0}"; export ROS_DOMAIN_ID="${TFG_SIM_ROS_DOMAIN_ID:-42}"; export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp; unset ROS2CLI_NO_DAEMON; if [[ -n "${TFG_SIM_CYCLONEDDS_URI:-}" ]]; then export CYCLONEDDS_URI="$TFG_SIM_CYCLONEDDS_URI"; else unset CYCLONEDDS_URI; fi; ros2 daemon stop >/dev/null 2>&1 || true; ros2 daemon start >/dev/null 2>&1 || true; sleep 2; echo "Dominio de simulacion: $ROS_DOMAIN_ID"; echo; echo "Servicio HRI:"; ros2 service list | grep -E "^/hri/submit_high_level_command$" || true; echo; echo "Accion Nav2:"; ros2 action list | grep -E "^/navigate_to_pose$" || true; echo; echo "Topicos visuales:"; ros2 topic list | grep -E "^/cmd_vel$|^/map$|^/odom$|^/tf$|^/scan$|^/tfg/sim_demo/(status|scene|arm_mock|trail|front_camera/image_raw|external_camera/image_raw|d1_mock/joint_states)$" || true; echo; echo "Estado adaptador:"; timeout --kill-after=1s 8 ros2 topic echo --once /tfg/sim_demo/status || true; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "13-parar-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/stop_voice_nav2_demo.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "14-regenerar-mundo-mapa.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$HOME/TFG/TFG"; ./scripts/generate_tfg_semantic_world.sh; ./scripts/smoke_tfg_semantic_world.sh; echo; echo "SDF: config/gazebo/tfg_demo_stations.sdf"; echo "Mapa: config/maps/tfg_semantic_demo.yaml"; echo "Metadata: config/maps/tfg_semantic_demo_metadata.json"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "15-abrir-mapas.sh" '#!/usr/bin/env bash
xdg-open "$HOME/TFG/TFG/config/maps" >/dev/null 2>&1 || true'

write_script "16-abrir-mundo-gazebo.sh" '#!/usr/bin/env bash
xdg-open "$HOME/TFG/TFG/config/gazebo" >/dev/null 2>&1 || true'

write_entry "00 Lanzar demo Voz Nav2.desktop" "00 Lanzar demo Voz Nav2" "Arranca panel, Gazebo, RViz2, Nav2 y adaptador HRI" "$bin_dir/00-lanzar-demo-voz-nav2.sh" audio-input-microphone
write_entry "01 Abrir panel voz.desktop" "01 Abrir panel voz" "Abre http://127.0.0.1:8000/demo" "$bin_dir/01-abrir-panel-voz.sh" web-browser
write_entry "02 Abrir RViz demo.desktop" "02 Abrir RViz demo" "Abre RViz con mapa, Nav2, estaciones, camaras y brazo mock" "$bin_dir/02-abrir-rviz-demo.sh" rviz2
write_entry "03 Abrir Gazebo cliente.desktop" "03 Abrir Gazebo cliente" "Abre Gazebo contra el servidor de la demo ya lanzada" "$bin_dir/03-abrir-gazebo-cliente.sh" gazebo
write_entry "04 Abrir visualizadores.desktop" "04 Abrir visualizadores" "Abre RViz y Gazebo cliente con la configuracion de la demo" "$bin_dir/04-abrir-visualizadores.sh" video-display
write_entry "05 PARADA EXTREMA.desktop" "05 PARADA EXTREMA" "Envia stop directo y Twist cero sin iniciar una ruta nueva" "$bin_dir/05-parada-extrema.sh" process-stop
write_entry "06 Smoke movimiento.desktop" "06 Smoke movimiento" "Comprueba que una orden mueve /odom" "$bin_dir/06-smoke-movimiento.sh" utilities-system-monitor
write_entry "07 Smoke contrato visual.desktop" "07 Smoke contrato visual" "Prueba camaras, brazo mock y objetivo Nav2 nombrado" "$bin_dir/07-smoke-contrato-visual.sh" utilities-system-monitor
write_entry "08 Smoke stress seguridad.desktop" "08 Smoke stress seguridad" "Prueba geofence, abort, saturacion y rosbag2" "$bin_dir/08-smoke-stress.sh" utilities-system-monitor
write_entry "09 Smoke catalogo acciones.desktop" "09 Smoke catalogo acciones" "Audita todas las acciones permitidas" "$bin_dir/09-smoke-catalogo-acciones.sh" utilities-system-monitor
write_entry "10 Smoke mundo semantico.desktop" "10 Smoke mundo semantico" "Valida generador SDF y mapa" "$bin_dir/10-smoke-mundo-semantico.sh" utilities-system-monitor
write_entry "11 Abrir logs.desktop" "11 Abrir logs" "Abre la carpeta de logs de la ultima demo" "$bin_dir/11-abrir-logs.sh" folder
write_entry "12 Estado ROS demo.desktop" "12 Estado ROS demo" "Lista servicios, topicos y estado HRI" "$bin_dir/12-estado-ros-demo.sh" utilities-terminal
write_entry "13 Parar demo.desktop" "13 Parar demo" "Para Docker, Gazebo, RViz2, Nav2 y adaptador" "$bin_dir/13-parar-demo.sh" process-stop
write_entry "14 Regenerar mundo y mapa.desktop" "14 Regenerar mundo y mapa" "Ejecuta el generador determinista SDF + mapa semantico" "$bin_dir/14-regenerar-mundo-mapa.sh" applications-engineering
write_entry "15 Abrir mapas generados.desktop" "15 Abrir mapas generados" "Abre config/maps con yaml, pgm y metadata" "$bin_dir/15-abrir-mapas.sh" folder
write_entry "16 Abrir mundo Gazebo.desktop" "16 Abrir mundo Gazebo" "Abre config/gazebo con el SDF del escenario" "$bin_dir/16-abrir-mundo-gazebo.sh" folder

cat >"$target_dir/README_USO.txt" <<'EOF'
V2 visualizacion - demo voz + simulacion

Orden recomendado:

1. Doble click en "00 Lanzar demo Voz Nav2".
2. Espera a ver "[PASS] Demo lista" en la terminal.
3. Si el navegador no se abre solo, usa "01 Abrir panel voz".
4. Si necesitas reabrir ventanas, usa "02 Abrir RViz demo", "03 Abrir Gazebo cliente" o "04 Abrir visualizadores".
5. Para cortar movimiento sin planificar ruta nueva, usa "05 PARADA EXTREMA".
6. Para verificar que la base mueve de verdad, usa "06 Smoke movimiento".
7. Para verificar camaras, brazo mock y Nav2 nombrado, usa "07 Smoke contrato visual".
8. Para stress de seguridad y regresion, usa "08 Smoke stress seguridad".
9. Para auditar todas las acciones permitidas, usa "09 Smoke catalogo acciones".
10. Para validar el SDF/mapa generado, usa "10 Smoke mundo semantico".
11. Para regenerar el SDF/mapa semantico, usa "14 Regenerar mundo y mapa".
12. Para revisar artefactos, usa "15 Abrir mapas generados" o "16 Abrir mundo Gazebo".
13. Para cerrar todo, usa "13 Parar demo".

Notas:

- No empieces a probar hasta que el lanzador diga "[PASS] Demo lista".
- El lanzador valida /odom y /cmd_vel antes de declarar lista la demo.
- RViz carga la vista propia con plan Nav2, trayectoria, estaciones, D1 MOCK y camaras; con GPU muestra tambien mapas raster y con llvmpipe usa el perfil software estable.
- Las camaras y el brazo son mocks ROS sustituibles; la locomocion de TurtleBot/Nav2 es real en Gazebo.
- "05 PARADA EXTREMA" llama a /api/emergency-stop y publica Twist cero en /cmd_vel. No equivale al abort a zona segura, porque no inicia movimiento posterior.
- La simulacion utiliza CycloneDDS en ROS_DOMAIN_ID=42; ese dominio la separa del laboratorio y permite que RViz se conecte tras el arranque.
- Si GNOME muestra "Untrusted application launcher", click derecho sobre el icono y "Allow Launching".
- Los logs quedan en ~/TFG/TFG/var/voice_nav2_demo/latest.
- El panel principal es http://127.0.0.1:8000/demo.
- Este instalador limpia del Desktop raiz los accesos antiguos `tfg-*.desktop` y deja la demo agrupada dentro de esta carpeta.
EOF

gio set "$target_dir" metadata::nautilus-icon-view-sort-by name >/dev/null 2>&1 || true

cat <<EOF
[PASS] Carpeta V2 visualizacion preparada.
Ruta: $target_dir
Lanzador principal: $target_dir/00 Lanzar demo Voz Nav2.desktop
EOF

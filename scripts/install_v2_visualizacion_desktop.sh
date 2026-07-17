#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
desktop_root="${XDG_DESKTOP_DIR:-}"
if [[ -z "$desktop_root" ]] && command -v xdg-user-dir >/dev/null 2>&1; then
  desktop_root="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
fi
desktop_root="${desktop_root:-$HOME/Desktop}"
old_target_dir="$desktop_root/V2 visualizacion"
bin_dir="$HOME/.local/bin/tfg-v2"
app_dir="$HOME/.local/share/applications"
desktop_trust_pending="no"

mkdir -p "$bin_dir" "$app_dir" "$desktop_root"
rm -f "$old_target_dir"/*.desktop "$old_target_dir"/README_USO.txt "$old_target_dir"/.tfg-generated-launchers
rm -f "$old_target_dir"/bin/*.sh "$old_target_dir"/bin/*.c
rmdir "$old_target_dir/bin" "$old_target_dir" >/dev/null 2>&1 || true
rm -f "$bin_dir"/*.sh
rm -f "$app_dir"/tfg-v2-*.desktop
rm -f "$desktop_root"/V2\ *.desktop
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
  tfg-go2-lab-safe-stop.desktop
  tfg-go2-lab-safe-voice.desktop
  tfg-go2-static-readiness.desktop
  rviz-bueno-camara.desktop
)
for legacy_entry in "${legacy_root_entries[@]}"; do
  rm -f "$desktop_root/$legacy_entry" "$app_dir/$legacy_entry"
done

repo_env='TFG_DESKTOP_REPO_ROOT="${TFG_REPO_ROOT:-__TFG_REPO_ROOT__}"
export TFG_DESKTOP_REPO_ROOT'
repo_env="${repo_env/__TFG_REPO_ROOT__/$repo_root}"

terminal_launcher="${repo_env}"'
run_in_terminal() {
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
  local app_file="${file// /-}"
  local app_target="$app_dir/tfg-v2-$app_file"
  local desktop_target="$desktop_root/$file"
  cat >"$app_target" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec="$exec_path"
Icon=$icon
Terminal=false
StartupNotify=true
Categories=Science;Robotics;
EOF
  chmod +x "$app_target"
  cp "$app_target" "$desktop_target"
  chmod +x "$desktop_target"
  if command -v gio >/dev/null 2>&1 && \
    gio set "$desktop_target" metadata::trusted true >/dev/null 2>&1; then
    return
  fi
  desktop_trust_pending="yes"
}

write_script "00-centro-control.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
launcher="$TFG_DESKTOP_REPO_ROOT/scripts/tfg_control_center_desktop.sh"
if [[ ! -x "$launcher" ]]; then
  run_in_terminal '"'"'echo "[FAIL] No se encuentra el lanzador del Centro de Control: $launcher"; echo "Reinstala los iconos desde el checkout actual."; echo; read -rp "Pulsa Enter para cerrar esta terminal..." _; exit 127'"'"'
fi
exec "$launcher" "$TFG_DESKTOP_REPO_ROOT"'

write_script "00-lanzar-demo-voz-nav2.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/run_voice_nav2_demo.sh --backend whisper; echo; echo "Demo con microfono real local lista. Si quieres cortar movimiento usa V2 05 PARADA SOFTWARE; para cerrar todo usa V2 13 Parar demo."; exec bash'"'"''

write_script "01-abrir-panel-voz.sh" '#!/usr/bin/env bash
xdg-open http://127.0.0.1:8000/demo >/dev/null 2>&1 || true'

write_script "02-abrir-rviz-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; source ./scripts/source_ros_env.sh; source ./scripts/source_active_simulation_env.sh; unset ROS2CLI_NO_DAEMON; rviz_config="$PWD/config/rviz/voice_nav2_sim_demo.rviz"; rviz_software="$PWD/config/rviz/voice_nav2_sim_demo_software.rviz"; if [[ "${TFG_RVIZ_FORCE_FULL:-0}" != "1" && -f "$rviz_software" ]] && command -v glxinfo >/dev/null 2>&1 && glxinfo -B 2>/dev/null | grep -qiE "llvmpipe|software rasterizer"; then rviz_config="$rviz_software"; echo "[WARN] llvmpipe detectado: RViz usa perfil software estable."; fi; echo "[TFG] Abriendo RViz: $rviz_config"; exec rviz2 -d "$rviz_config" --ros-args -p use_sim_time:=true'"'"''

write_script "03-abrir-gazebo-cliente.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; source ./scripts/source_ros_env.sh; source ./scripts/source_active_simulation_env.sh; export GAZEBO_MODEL_DATABASE_URI=""; echo "[TFG] Abriendo cliente Gazebo contra gzserver existente..."; exec gzclient'"'"''

write_script "04-abrir-visualizadores.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; source ./scripts/source_ros_env.sh; source ./scripts/source_active_simulation_env.sh; export GAZEBO_MODEL_DATABASE_URI=""; unset ROS2CLI_NO_DAEMON; mkdir -p "$PWD/var/voice_nav2_demo"; rviz_config="$PWD/config/rviz/voice_nav2_sim_demo.rviz"; rviz_software="$PWD/config/rviz/voice_nav2_sim_demo_software.rviz"; if [[ "${TFG_RVIZ_FORCE_FULL:-0}" != "1" && -f "$rviz_software" ]] && command -v glxinfo >/dev/null 2>&1 && glxinfo -B 2>/dev/null | grep -qiE "llvmpipe|software rasterizer"; then rviz_config="$rviz_software"; fi; nohup gzclient > "$PWD/var/voice_nav2_demo/manual_gzclient.log" 2>&1 & nohup rviz2 -d "$rviz_config" --ros-args -p use_sim_time:=true > "$PWD/var/voice_nav2_demo/manual_rviz2.log" 2>&1 & echo "[PASS] Visualizadores solicitados."; echo "RViz: $rviz_config"; echo "Logs: var/voice_nav2_demo/manual_*.log"; echo; read -rp "Pulsa Enter para cerrar esta terminal..." _'"'"''

write_script "05-parada-extrema.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/tfg_emergency_stop.sh; status=$?; echo; if [[ "$status" -ne 0 ]]; then echo "[SAFETY] La parada software no quedo plenamente confirmada. Usa la parada fisica si hay hardware conectado."; fi; read -rp "Pulsa Enter para cerrar..." _; exit "$status"'"'"''

write_script "06-smoke-movimiento.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_voice_nav2_motion.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "07-smoke-contrato-visual.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_voice_nav2_contract.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "08-smoke-stress.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_voice_nav2_stress.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "09-smoke-catalogo-acciones.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_voice_nav2_action_catalog.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "25-smoke-seguridad-nav2.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_nav2_safety_layers.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "26-benchmark-comprension-hri.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/benchmark_semantic_interpreters.sh --backend "${TFG_SEMANTIC_BENCHMARK_BACKEND:-rules}" --compact; echo; echo "Benchmark offline terminado. No usa ROS, red, modelos ni robot real."; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "10-smoke-mundo-semantico.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/smoke_tfg_semantic_world.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "11-abrir-logs.sh" '#!/usr/bin/env bash
'"${repo_env}"'
xdg-open "$TFG_DESKTOP_REPO_ROOT/var/voice_nav2_demo/latest" >/dev/null 2>&1 || true'

write_script "12-estado-ros-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; source ./scripts/source_ros_env.sh; source ./scripts/source_active_simulation_env.sh; source "$TFG_DESKTOP_REPO_ROOT/scripts/lib/ros2_cli_daemon.sh"; tfg_reset_ros2_cli_daemon; sleep 1; echo "Dominio de simulacion: $ROS_DOMAIN_ID"; echo; echo "Servicio HRI:"; ros2 service list | grep -E "^/hri/submit_high_level_command$" || true; echo; echo "Accion Nav2:"; ros2 action list | grep -E "^/navigate_to_pose$" || true; echo; echo "Topicos visuales:"; ros2 topic list | grep -E "^/cmd_vel$|^/map$|^/odom$|^/tf$|^/scan$|^/tfg/sim_demo/(status|scene|arm_mock|trail|front_camera/image_raw|external_camera/image_raw|d1_mock/joint_states)$" || true; echo; echo "Estado adaptador:"; timeout --kill-after=1s 8 ros2 topic echo --once /tfg/sim_demo/status || true; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "13-parar-demo.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/stop_voice_nav2_demo.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "14-regenerar-mundo-mapa.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/generate_tfg_semantic_world.sh; ./scripts/smoke_tfg_semantic_world.sh; echo; echo "SDF: config/gazebo/tfg_demo_stations.sdf"; echo "Mapa: config/maps/tfg_semantic_demo.yaml"; echo "Metadata: config/maps/tfg_semantic_demo_metadata.json"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "15-abrir-mapas.sh" '#!/usr/bin/env bash
'"${repo_env}"'
xdg-open "$TFG_DESKTOP_REPO_ROOT/config/maps" >/dev/null 2>&1 || true'

write_script "16-abrir-mundo-gazebo.sh" '#!/usr/bin/env bash
'"${repo_env}"'
xdg-open "$TFG_DESKTOP_REPO_ROOT/config/gazebo" >/dev/null 2>&1 || true'

write_script "17-lanzar-demo-tecnica-mock.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/run_voice_nav2_demo.sh --backend mock; echo; echo "Modo tecnico mock: prueba texto y smokes; el microfono no se transcribe."; exec bash'"'"''

write_script "18-go2-lab-voz-segura.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; gate="${TFG_GO2_GATE_REPORT_PATH:-$TFG_DESKTOP_REPO_ROOT/var/go2_lab_safe/gate_evidence/report_latest.json}"; if [[ -z "${TFG_GO2_INTERFACE:-}" || ! -f "$gate" ]]; then echo "PRIMER CONTACTO GO2: preparacion local sin tocar red ni robot."; ./scripts/go2_lab_day.sh prepare; echo; echo "Antes de abrir voz configura TFG_GO2_INTERFACE en ~/.config/tfg/ros_lab.env y completa los gates presenciales."; echo "Gate esperado: $gate"; else ./scripts/go2_lab_day.sh session --backend "${TFG_GO2_LAB_VOICE_BACKEND:-whisper}" --interface "$TFG_GO2_INTERFACE" --gate-report "$gate" --no-preflight --no-open-ufw; fi; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "19-go2-lab-marcadores.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/prepare_go2_lab_safe_assets.sh --open; echo; echo "Marcadores y checklist listos. Imprime 23, 32 y 40 antes de pedir aproximaciones reales."; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "20-go2-lab-stop.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/stop_go2_lab_safe_voice.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "21-go2-static-readiness.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; ./scripts/go2_lab_static_readiness.sh --no-preflight --no-open-ufw --no-ping --no-probe --timeout "${TFG_GO2_STATIC_TIMEOUT:-6}"; echo; echo "Auditoria local sin modificar red ni sondear el robot. Logs en var/go2_lab_safe/static_readiness_*"; read -rp "Pulsa Enter para cerrar..." _'"'"''

write_script "22-elegir-escenario-simulacion.sh" '#!/usr/bin/env bash
'"${terminal_launcher}"'
run_in_terminal '"'"'cd "$TFG_DESKTOP_REPO_ROOT"; echo "Escenarios disponibles:"; echo "  1) lab_basic       - explicacion clara y regresion visual rapida"; echo "  2) lab_semantic    - demo tecnica con zonas y rutas cerradas"; echo "  3) lab_obstacles   - Nav2, geofence y recovery"; echo "  4) lab_interaction - objetos portables y camaras mock"; echo "  5) lab_discovery   - laboratorio abierto con objetos descubiertos"; echo "  6) lab_office      - oficina realista con mobiliario y HRI"; echo "  7) lab_stress      - objetivo imposible y pruebas severas"; echo; read -rp "Seleccion [1-7, default 5]: " choice; case "${choice:-5}" in 1) scenario=lab_basic ;; 2) scenario=lab_semantic ;; 3) scenario=lab_obstacles ;; 4) scenario=lab_interaction ;; 5) scenario=lab_discovery ;; 6) scenario=lab_office ;; 7) scenario=lab_stress ;; *) echo "Seleccion no valida."; read -rp "Pulsa Enter para cerrar..." _; exit 2 ;; esac; echo; echo "Lanzando $scenario..."; ./scripts/run_voice_nav2_demo.sh --backend "${TFG_SIM_VOICE_BACKEND:-whisper}" --scenario "$scenario"; echo; exec bash'"'"''

write_entry "V2 00 Centro de Control.desktop" "V2 00 Centro de Control" "Entrada unica renovada: simulador, robot real, voz, tests y evidencias" "$bin_dir/00-centro-control.sh" applications-engineering
write_entry "V2 23 Demo voz real avanzada.desktop" "V2 23 Demo voz real avanzada" "Avanzado: arranca Gazebo/RViz2/Nav2 y ASR Whisper directos (la entrada principal es V2 00 Centro de Control)" "$bin_dir/00-lanzar-demo-voz-nav2.sh" audio-input-microphone
write_entry "V2 24 Panel HRI avanzado.desktop" "V2 24 Panel HRI avanzado" "Avanzado/interno: panel /demo (el flujo principal es V2 00 Centro de Control)" "$bin_dir/01-abrir-panel-voz.sh" web-browser
write_entry "V2 02 Abrir RViz demo.desktop" "V2 02 Abrir RViz demo" "Abre RViz con mapa, Nav2, estaciones, camaras y brazo mock" "$bin_dir/02-abrir-rviz-demo.sh" applications-graphics
write_entry "V2 03 Abrir Gazebo cliente.desktop" "V2 03 Abrir Gazebo cliente" "Abre Gazebo contra el servidor de la demo ya lanzada" "$bin_dir/03-abrir-gazebo-cliente.sh" applications-games
write_entry "V2 04 Abrir visualizadores.desktop" "V2 04 Abrir visualizadores" "Abre RViz y Gazebo cliente con la configuracion de la demo" "$bin_dir/04-abrir-visualizadores.sh" applications-graphics
write_entry "V2 05 PARADA SOFTWARE.desktop" "V2 05 PARADA SOFTWARE" "Solicita stop por la ruta activa; en robot real exige comprobar la parada fisica" "$bin_dir/05-parada-extrema.sh" process-stop
write_entry "V2 06 Smoke movimiento.desktop" "V2 06 Smoke movimiento" "Comprueba que una orden mueve /odom" "$bin_dir/06-smoke-movimiento.sh" utilities-system-monitor
write_entry "V2 07 Smoke contrato visual.desktop" "V2 07 Smoke contrato visual" "Prueba camaras, brazo mock y objetivo Nav2 nombrado" "$bin_dir/07-smoke-contrato-visual.sh" utilities-system-monitor
write_entry "V2 08 Smoke stress seguridad.desktop" "V2 08 Smoke stress seguridad" "Prueba geofence, abort, saturacion y rosbag2" "$bin_dir/08-smoke-stress.sh" utilities-system-monitor
write_entry "V2 25 Smoke seguridad Nav2.desktop" "V2 25 Smoke seguridad Nav2" "Verifica cadena fail-closed cmd_vel_safe, keepout y rechazo de goal fuera del geofence" "$bin_dir/25-smoke-seguridad-nav2.sh" utilities-system-monitor
write_entry "V2 26 Benchmark comprension HRI.desktop" "V2 26 Benchmark comprension HRI" "Mide comprension natural offline contra el contrato SemanticInterpreter" "$bin_dir/26-benchmark-comprension-hri.sh" utilities-system-monitor
write_entry "V2 09 Smoke catalogo acciones.desktop" "V2 09 Smoke catalogo acciones" "Audita todas las acciones permitidas" "$bin_dir/09-smoke-catalogo-acciones.sh" utilities-system-monitor
write_entry "V2 10 Smoke mundo semantico.desktop" "V2 10 Smoke mundo semantico" "Valida generador SDF y mapa" "$bin_dir/10-smoke-mundo-semantico.sh" utilities-system-monitor
write_entry "V2 11 Abrir logs.desktop" "V2 11 Abrir logs" "Abre la carpeta de logs de la ultima demo" "$bin_dir/11-abrir-logs.sh" folder
write_entry "V2 12 Estado ROS demo.desktop" "V2 12 Estado ROS demo" "Lista servicios, topicos y estado HRI" "$bin_dir/12-estado-ros-demo.sh" utilities-terminal
write_entry "V2 13 Parar demo.desktop" "V2 13 Parar demo" "Para Docker, Gazebo, RViz2, Nav2 y adaptador" "$bin_dir/13-parar-demo.sh" process-stop
write_entry "V2 14 Regenerar mundo y mapa.desktop" "V2 14 Regenerar mundo y mapa" "Ejecuta el generador determinista SDF + mapa semantico" "$bin_dir/14-regenerar-mundo-mapa.sh" applications-engineering
write_entry "V2 15 Abrir mapas generados.desktop" "V2 15 Abrir mapas generados" "Abre config/maps con yaml, pgm y metadata" "$bin_dir/15-abrir-mapas.sh" folder
write_entry "V2 16 Abrir mundo Gazebo.desktop" "V2 16 Abrir mundo Gazebo" "Abre config/gazebo con el SDF del escenario" "$bin_dir/16-abrir-mundo-gazebo.sh" folder
write_entry "V2 17 Lanzar demo tecnica sin micro.desktop" "V2 17 Lanzar demo tecnica sin micro" "Modo mock reproducible para texto y smokes; no transcribe el microfono" "$bin_dir/17-lanzar-demo-tecnica-mock.sh" utilities-terminal
write_entry "V2 18 Go2 Lab Voz Segura.desktop" "V2 18 Go2 Lab Voz Segura" "Sesion read-only con D455 orbital, gates, telemetria y movimiento bloqueado" "$bin_dir/18-go2-lab-voz-segura.sh" audio-input-microphone
write_entry "V2 19 Go2 Assets laboratorio.desktop" "V2 19 Go2 Assets laboratorio" "Genera ArUco fisicos y checklist de laboratorio seguro" "$bin_dir/19-go2-lab-marcadores.sh" image-x-generic
write_entry "V2 20 Go2 Lab STOP.desktop" "V2 20 Go2 Lab STOP" "Para gateway seguro, D455 orbital y diagnostico de camara Go2" "$bin_dir/20-go2-lab-stop.sh" process-stop
write_entry "V2 21 Go2 Static Readiness.desktop" "V2 21 Go2 Static Readiness" "Audita red, DDS, topicos, TF y camaras sin mandar movimiento" "$bin_dir/21-go2-static-readiness.sh" utilities-system-monitor
write_entry "V2 22 Elegir escenario simulacion.desktop" "V2 22 Elegir escenario simulacion" "Lanza la demo con lab_basic, semantic, obstacles, interaction, discovery, office o stress" "$bin_dir/22-elegir-escenario-simulacion.sh" applications-engineering

update-desktop-database "$app_dir" >/dev/null 2>&1 || true

if [[ "$desktop_trust_pending" == "yes" ]]; then
  echo "[WARN] No se pudo marcar algun icono como confiable mediante gio. En GNOME: click derecho sobre el icono y selecciona Allow Launching." >&2
fi

install_manifest="$bin_dir/.install-manifest.sha256"
sha256sum \
  "$repo_root/scripts/install_v2_visualizacion_desktop.sh" \
  "$repo_root/scripts/tfg_control_center_desktop.sh" \
  "$bin_dir"/*.sh \
  "$app_dir"/tfg-v2-*.desktop \
  "$desktop_root"/V2\ *.desktop \
  >"$install_manifest"

cat <<EOF
[PASS] Iconos V2 instalados en el escritorio Ubuntu.
Escritorio: $desktop_root
Lanzador principal: $desktop_root/V2 00 Centro de Control.desktop
Manifiesto de integridad: $install_manifest
Los iconos viejos de la pila anterior se han retirado del escritorio.
EOF

#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
bin_dir="$HOME/.local/bin"
app_dir="$HOME/.local/share/applications"
desktop_dir="$HOME/Desktop"

mkdir -p "$bin_dir" "$app_dir" "$desktop_dir"

write_wrapper() {
  local name="$1"
  local body="$2"
  local path="$bin_dir/$name"
  local repo_expr='${TFG_REPO_ROOT:-__TFG_REPO_ROOT__}'
  repo_expr="${repo_expr/__TFG_REPO_ROOT__/$repo_root}"
  body="${body//\$\{TFG_REPO_ROOT:-\$HOME\/TFG\/TFG\}/$repo_expr}"
  body="${body//\$HOME\/TFG\/TFG/$repo_expr}"
  printf '%s\n' "$body" >"$path"
  chmod +x "$path"
  echo "$path"
}

cleanup_desktop_entry() {
  local file="$1"
  rm -f "$app_dir/$file" "$desktop_dir/$file"
}

terminal_cmd='term="${TERMINAL:-}"; if [[ -z "$term" ]]; then if command -v gnome-terminal >/dev/null 2>&1; then term=gnome-terminal; else term=x-terminal-emulator; fi; fi'

write_wrapper tfg-ros-shell '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_ros_env.sh; echo "TFG ROS shell"; exec bash'"'"

write_wrapper tfg-doctor '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/update_host_repos.sh; ./scripts/doctor_bootstrap_ready.sh; ./scripts/doctor_ubuntu_robotics_tools.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-rviz '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_ros_env.sh
exec rviz2'

write_wrapper tfg-gazebo '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_ros_env.sh
export GAZEBO_MODEL_DATABASE_URI="${GAZEBO_MODEL_DATABASE_URI:-}"
export GAZEBO_MODEL_PATH="$HOME/TFG/TFG/ros2_ws/src/bringup/robot_bringup/models/tfg_go2:$HOME/TFG/TFG/ros2_ws/src/bringup/robot_bringup/models:/usr/share/gazebo-11/models:${GAZEBO_MODEL_PATH:-}"
exec gazebo --verbose'

write_wrapper tfg-nav2-gui '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_nav2_sim.sh --gui; exec bash'"'"

write_wrapper tfg-nav2-slam-gui '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_nav2_sim.sh --gui --slam; exec bash'"'"

write_wrapper tfg-voice-nav2-demo '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/run_voice_nav2_demo.sh --backend "${TFG_VOICE_DEMO_BACKEND:-whisper}"; exec bash'"'"

write_wrapper tfg-stop-voice-nav2-demo '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/stop_voice_nav2_demo.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-moveit '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_ros_env.sh
exec ros2 run moveit_setup_assistant moveit_setup_assistant'

write_wrapper tfg-moveit-panda '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_moveit_basic.sh; exec bash'"'"

write_wrapper tfg-rqt '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_ros_env.sh
exec rqt'

write_wrapper tfg-aruco-markers '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_ros_env.sh
./scripts/generate_lab_markers.sh --open
./scripts/smoke_aruco_basic.sh --show-marker
xdg-open "$HOME/TFG/TFG/var/lab_markers" >/dev/null 2>&1 || true'

write_wrapper tfg-aruco-camera '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/smoke_aruco_basic.sh --camera auto --view --timeout 120; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-aruco-topic '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_unitree_go2_env.sh; ./scripts/smoke_aruco_basic.sh --image-topic "${TFG_ARUCO_IMAGE_TOPIC:-/image_raw}" --camera-info-topic "${TFG_ARUCO_CAMERA_INFO_TOPIC:-/camera_info}" --view --timeout 120; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-lab-dds '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/configure_ros_lab_network.sh --auto; ./scripts/doctor_ros_lab_network.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-ethernet '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/preflight_go2_ethernet.sh --auto; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-ros-shell '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; source ./scripts/source_unitree_go2_env.sh; echo "TFG Go2 ROS shell"; echo "Interfaz DDS: ${CYCLONEDDS_URI:-sin configurar}"; echo "Unitree setup: ${TFG_UNITREE_ROS2_SETUP_LOADED:-pendiente}"; exec bash'"'"

write_wrapper tfg-go2-camera-view '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/go2_camera_view.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-probe '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/probe_go2_observability.sh --interface "${TFG_GO2_INTERFACE:-}" --timeout "${TFG_GO2_OBSERVABILITY_TIMEOUT:-4}"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-static-readiness '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/go2_lab_static_readiness.sh --interface "${TFG_GO2_INTERFACE:-}" --timeout "${TFG_GO2_STATIC_TIMEOUT:-6}"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-rviz-observability '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_unitree_go2_ros_graph_env.sh
exec ./scripts/go2_rviz_observability.sh'

write_wrapper tfg-go2-rqt-observability '#!/usr/bin/env bash
cd "$HOME/TFG/TFG"
source ./scripts/source_unitree_go2_ros_graph_env.sh
exec ./scripts/go2_rqt_observability.sh'

write_wrapper tfg-go2-front-camera-rviz '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/go2_front_camera_rviz.sh --interface "${TFG_GO2_INTERFACE:-}"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-front-camera-snapshot '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/go2_front_camera_bridge.sh --interface "${TFG_GO2_INTERFACE:-}" --once --snapshot "$HOME/TFG/TFG/var/go2_camera/front-camera-latest.jpg"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-lab-safe-voice '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "${TFG_REPO_ROOT:-$HOME/TFG/TFG}"; ./scripts/go2_lab_day.sh session --backend "${TFG_GO2_LAB_VOICE_BACKEND:-whisper}"; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

write_wrapper tfg-go2-lab-safe-stop '#!/usr/bin/env bash
'"$terminal_cmd"'
exec "$term" -- bash -lc '"'"'cd "$HOME/TFG/TFG"; ./scripts/stop_go2_lab_safe_voice.sh; echo; read -rp "Pulsa Enter para cerrar..." _'"'"

cleanup_desktop_entry tfg-go2-camera-view.desktop
cleanup_desktop_entry tfg-go2-front-camera-rviz.desktop
cleanup_desktop_entry tfg-go2-front-camera-snapshot.desktop

make_desktop() {
  local file="$1"
  local name="$2"
  local comment="$3"
  local exec_path="$4"
  local icon="$5"
  local terminal="${6:-false}"
  local target="$app_dir/$file"
  cat >"$target" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec=$exec_path
Icon=$icon
Terminal=$terminal
Categories=Science;Robotics;
EOF
  chmod +x "$target"
  cp "$target" "$desktop_dir/$file"
  chmod +x "$desktop_dir/$file"
  gio set "$desktop_dir/$file" metadata::trusted true >/dev/null 2>&1 || true
}

make_desktop tfg-ros-shell.desktop "TFG ROS Shell" "Terminal ROS2 preparada" "$bin_dir/tfg-ros-shell" utilities-terminal
make_desktop tfg-doctor.desktop "TFG Doctor" "Valida el host y la pila ROS" "$bin_dir/tfg-doctor" emblem-system
make_desktop tfg-rviz.desktop "TFG RViz2" "Visualizador RViz2" "$bin_dir/tfg-rviz" applications-graphics
make_desktop tfg-gazebo.desktop "TFG Gazebo" "Gazebo clasico con modelos locales" "$bin_dir/tfg-gazebo" applications-games
make_desktop tfg-nav2-gui.desktop "TFG Go2 Nav2" "Simulacion Go2 visual con Nav2" "$bin_dir/tfg-nav2-gui" applications-engineering
make_desktop tfg-nav2-slam-gui.desktop "TFG Go2 SLAM" "Simulacion Go2 visual con SLAM" "$bin_dir/tfg-nav2-slam-gui" applications-science
make_desktop tfg-voice-nav2-demo.desktop "TFG Go2 Voz + Nav2" "Centro de Control conectado al Go2 visual, RViz y Gazebo" "$bin_dir/tfg-voice-nav2-demo" audio-input-microphone
make_desktop tfg-stop-voice-nav2-demo.desktop "TFG Stop Voz + Nav2" "Para la demo de voz y simulacion" "$bin_dir/tfg-stop-voice-nav2-demo" process-stop
make_desktop tfg-moveit.desktop "TFG MoveIt Setup" "Asistente MoveIt" "$bin_dir/tfg-moveit" applications-engineering
make_desktop tfg-moveit-panda.desktop "TFG MoveIt Panda" "Demo MoveIt Panda" "$bin_dir/tfg-moveit-panda" applications-engineering
make_desktop tfg-rqt.desktop "TFG rqt" "Herramientas graficas ROS rqt" "$bin_dir/tfg-rqt" applications-utilities
make_desktop tfg-aruco-markers.desktop "TFG ArUco Markers" "Marcadores ArUco de ejemplo" "$bin_dir/tfg-aruco-markers" image-x-generic
make_desktop tfg-aruco-camera.desktop "TFG ArUco Camera" "Smoke ArUco con camara USB" "$bin_dir/tfg-aruco-camera" camera-photo
make_desktop tfg-aruco-topic.desktop "TFG ArUco ROS Topic" "ArUco sobre topico de imagen ROS" "$bin_dir/tfg-aruco-topic" camera-photo
make_desktop tfg-lab-dds.desktop "TFG Lab DDS" "Configura CycloneDDS para laboratorio" "$bin_dir/tfg-lab-dds" network-workgroup
make_desktop tfg-go2-ethernet.desktop "TFG Go2 Ethernet" "Preflight Ethernet y DDS para Go2" "$bin_dir/tfg-go2-ethernet" network-wired
make_desktop tfg-go2-ros-shell.desktop "TFG Go2 ROS Shell" "Terminal ROS2 preparada para Go2 real" "$bin_dir/tfg-go2-ros-shell" utilities-terminal
make_desktop tfg-go2-probe.desktop "TFG Go2 Probe" "Sonda de observabilidad ROS y DDS para el Go2" "$bin_dir/tfg-go2-probe" utilities-system-monitor
make_desktop tfg-go2-static-readiness.desktop "TFG Go2 Static Readiness" "Auditoria estatica Go2 sin movimiento real" "$bin_dir/tfg-go2-static-readiness" utilities-system-monitor
make_desktop tfg-go2-rviz-observability.desktop "TFG Go2 RViz" "RViz diagnostico para TF, odom, cloud e imagen onboard" "$bin_dir/tfg-go2-rviz-observability" applications-graphics
make_desktop tfg-go2-rqt-observability.desktop "TFG Go2 rqt" "rqt preparado para la grafica ROS del Go2" "$bin_dir/tfg-go2-rqt-observability" applications-system
make_desktop rviz-bueno-camara.desktop "RViz Camara Go2 Diagnostico" "Abre solo la camara onboard diagnostica; la D455 orbital es la fuente primaria" "$bin_dir/tfg-go2-front-camera-rviz" camera-video
make_desktop tfg-go2-lab-safe-voice.desktop "TFG Go2 Lab Voz Segura" "Sesion read-only con D455 orbital, gates, telemetria y movimiento bloqueado" "$bin_dir/tfg-go2-lab-safe-voice" audio-input-microphone
make_desktop tfg-go2-lab-safe-stop.desktop "TFG Go2 Lab STOP" "Para gateway seguro, D455 orbital y diagnostico de camara Go2" "$bin_dir/tfg-go2-lab-safe-stop" process-stop

update-desktop-database "$app_dir" >/dev/null 2>&1 || true

cat <<EOF
[PASS] Launchers instalados.
Aplicaciones: $app_dir
Escritorio:   $desktop_dir

Si GNOME pide permiso, click derecho sobre el icono y "Allow Launching".
EOF

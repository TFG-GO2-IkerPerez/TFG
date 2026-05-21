# Next Steps

## Prioridad inmediata

1. preparar la reunion sin robot en Ubuntu con `./scripts/run_voice_nav2_demo.sh --backend whisper`,
2. compartir navegador `http://127.0.0.1:8000/demo` junto a RViz2/Gazebo,
3. ensenar `/api/action-contract` y `var/mock_reports/latest.json`,
4. explicar que `go_to_pose`, `approach_marker` e `inspect_marker` son contrato estable para Nav2/ArUco/MoveIt,
5. usar Windows solo como ruta de contingencia con `.\scripts\run_voice_demo.ps1 -Backend whisper`,
6. mantener la Ubuntu nativa con `./scripts/update_host_repos.sh`,
7. validar a diario con `./scripts/tfg_ubuntu_workstation.sh validate`,
8. para Go2 por cable, ejecutar `./scripts/preflight_go2_ethernet.sh --interface <iface>`; por defecto asigna `192.168.123.51/24` al PC y comprueba `192.168.123.18` y `192.168.123.161`,
9. pasar a DDS real, robot, `MoveIt` util sobre brazo y percepcion con ArUco real.

## Bloque tecnico inmediato

- seguir usando Windows para campanas mock, release y bundles,
- usar `run_voice_demo.ps1` como demo publica de reunion,
- usar `run_voice_nav2_demo.sh` cuando se quiera ensenar simulacion real en RViz/Gazebo,
- usar `professor_voice_demo` como campania especifica de voz/simulacion,
- usar `professor_visual_demo_text` cuando el backend ASR sea `whisper` u `openai`,
- conservar `validate_repo` como validacion base,
- usar `validate_mock_campaigns` para la pasada amplia,
- usar `doctor_bootstrap_ready.sh` como validacion Linux corta,
- usar `rosbag_record.sh`, `rosbag_info.sh` y `rosbag_play.sh` como capa minima de evidencia ROS en Ubuntu,
- usar `doctor_ubuntu_robotics_tools.sh` y `smoke_nav2_sim.sh` como capa minima de la fase `nav2`,
- usar `doctor_ubuntu_nvidia.sh` como evidencia de GPU, aceptando `WARN/PENDING` en equipos con `nomodeset`,
- usar `doctor_tailscale_access.sh` como evidencia VPN, aceptando `WARN/PENDING` si no hay login,
- usar `preflight_go2_ethernet.sh` como evidencia de interfaz Ethernet, CycloneDDS y descubrimiento ROS2 del Go2,
- usar `doctor_go2_camera_host.sh` como evidencia de que el host Ubuntu tiene la pila Python y RViz para la camara frontal,
- usar `probe_go2_observability.sh` como evidencia de si el host recibe o no TF, odometria, IMU, estado y video reales del Go2,
- mantener bundle y metricas como evidencia minima.

## Bloque de laboratorio inmediato

- host Ubuntu nativo ya preparado y estable,
- GUI local validada con `rviz2` y `Gazebo/gz`,
- primera bag `rosbag2` grabada y reproducida,
- preflight DDS ejecutado,
- interfaz de CycloneDDS fijada si hace falta,
- `ROS_LOCALHOST_ONLY` desactivado,
- host-only de camara Go2 preparado,
- primera validacion real del camino nativo.

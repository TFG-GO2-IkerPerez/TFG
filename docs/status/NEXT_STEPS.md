# Next Steps

## Prioridad inmediata

1. mantener la Ubuntu nativa con `./scripts/update_host_repos.sh`,
2. validar a diario con `./scripts/tfg_ubuntu_workstation.sh validate`,
3. smoke headless con `./scripts/tfg_ubuntu_workstation.sh smoke --headless`,
4. trabajar localmente con `source ./scripts/source_ros_env.sh`,
5. usar `rviz2`, `Gazebo/gz` y `rosbag2` como base diaria,
6. cerrar GUI local con `./scripts/tfg_ubuntu_workstation.sh smoke --gui-local`,
7. para Go2 por cable, ejecutar `./scripts/preflight_go2_ethernet.sh --interface <iface>`; por defecto asigna `192.168.123.51/24` al PC y comprueba `192.168.123.18` y `192.168.123.161`,
8. dejar el host Ubuntu listo para la camara frontal con `./scripts/bootstrap_go2_camera_host.sh` y `./scripts/go2_front_camera_rviz.sh`,
9. pasar a DDS real, robot, `MoveIt` util sobre brazo y percepcion con ArUco real.

## Bloque tecnico inmediato

- seguir usando Windows para campanas mock, release y bundles,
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

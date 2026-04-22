# Next Steps

## Prioridad inmediata

1. mantener la Ubuntu nativa con `./scripts/update_host_repos.sh`,
2. validar a diario con `./scripts/doctor_bootstrap_ready.sh`,
3. trabajar localmente con `source ./scripts/source_ros_env.sh`,
4. usar `rviz2`, `Gazebo/gz` y `rosbag2` como base diaria,
5. despues abrir `nav2`, `MoveIt`, `Aruco`, DDS real y mas tarde `hw-release`.

## Bloque tecnico inmediato

- seguir usando Windows para campanas mock, release y bundles,
- conservar `validate_repo` como validacion base,
- usar `validate_mock_campaigns` para la pasada amplia,
- usar `doctor_bootstrap_ready.sh` como validacion Linux corta,
- usar `rosbag_record.sh`, `rosbag_info.sh` y `rosbag_play.sh` como capa minima de evidencia ROS en Ubuntu,
- mantener bundle y metricas como evidencia minima.

## Bloque de laboratorio inmediato

- host Ubuntu nativo ya preparado y estable,
- GUI local validada con `rviz2` y `Gazebo/gz`,
- primera bag `rosbag2` grabada y reproducida,
- preflight DDS ejecutado,
- interfaz de CycloneDDS fijada si hace falta,
- primera validacion real del camino nativo.

# Current Status

## Fecha de corte

Estado revisado el **2026-04-23**.

## Resumen ejecutivo

- Fase actual: **Ubuntu nativo personal cerrada como workstation ROS base sin hardware real**.
- Windows esta validado para `dev`, `voice`, `sim` y `release`.
- El runner mock ya cubre campanas base y ampliadas.
- El gateway ya expone metricas y diagnostico.
- El repo ya genera bundles auditables para host y stack.
- El arranque de Ubuntu nativo ya quedo reducido a `tfg-cold-ssh.sh` + `tfg-cold-start-v2.sh`.
- La validacion Linux ya tiene un cierre corto con `doctor_bootstrap_ready.sh` y actualizacion diaria con `update_host_repos.sh`.
- Ubuntu nativo ya tiene `rviz2`, `gazebo/gz` y `rosbag2` como base publica cerrada.
- la fase `nav2 + simulacion local` ya queda preparada por scripts y guias, aunque aun no se ha validado en la maquina final de laboratorio.
- el alcance previsto de esa fase ya queda explicitado: `nav2` sobre mapa, marcadores `Aruco` para percepcion simplificada y `MoveIt` para agarre basico.

## Ya usable

- texto y audio con backend mock,
- campanas mock versionadas,
- `TaskManager` desacoplado mediante `HardwareRuntime`,
- `validate_repo` y `validate_ghcr_release`,
- `inventory_tfg_stack`, `doctor_tfg_host` y `collect_diagnostics`,
- bundles `var/diagnostics/bundles/latest.zip`,
- `source_ros_env.sh` y helpers `rosbag2`,
- tutorial completo de Ubuntu 22.04 Desktop nativo,
- guia diaria de ROS, Gazebo y `rosbag2`,
- guia separada de Windows + WSL2,
- arbol comun separado de `PRIVADO/`.

## No cerrado todavia

- DDS real de laboratorio,
- validacion efectiva de `nav2`, `MoveIt` y `Aruco` en el host final,
- `run_hw_release.sh`,
- adaptadores reales `Go2W` y `D1`,
- contratos finales externos.

# Current Status

## Fecha de corte

Estado revisado el **2026-04-23**.

## Resumen ejecutivo

- Fase actual: **Ubuntu nativo personal cerrada como workstation ROS/simulacion portable sin hardware real**.
- Windows esta validado para `dev`, `voice`, `sim` y `release`.
- El runner mock ya cubre campanas base y ampliadas.
- El gateway ya expone metricas y diagnostico.
- El repo ya genera bundles auditables para host y stack.
- El arranque de Ubuntu nativo queda reducido a `base fria/00-preparar-acceso.sh` + `base fria/01-instalar-stack-tfg.sh`.
- La validacion Linux ya tiene cierre agrupado con `tfg_ubuntu_workstation.sh validate`.
- Ubuntu nativo ya tiene `rviz2`, `gazebo/gz`, `rosbag2`, Nav2, MoveIt, ArUco y launchers como base publica.
- la fase `nav2 + simulacion local` queda preparada y validada en modo headless en el host personal; la GUI final depende de una maquina con GPU sana.
- el alcance previsto de esa fase ya queda explicitado: `nav2` sobre mapa, marcadores `Aruco` para percepcion simplificada y `MoveIt` para agarre basico.
- NVIDIA y Tailscale quedan contemplados con politica segura: no GRUB, no reinicio, auth key opcional y `WARN/PENDING` cuando dependan de hardware/login.
- Go2 por Ethernet queda documentado y automatizado con preflight de interfaz, IP temporal, CycloneDDS y descubrimiento ROS2.

## Ya usable

- texto y audio con backend mock,
- campanas mock versionadas,
- `TaskManager` desacoplado mediante `HardwareRuntime`,
- `validate_repo` y `validate_ghcr_release`,
- `inventory_tfg_stack`, `doctor_tfg_host` y `collect_diagnostics`,
- bundles `var/diagnostics/bundles/latest.zip`,
- `source_ros_env.sh` y helpers `rosbag2`,
- `tfg_ubuntu_workstation.sh setup|validate|smoke|all`,
- `bootstrap_ubuntu_tailscale.sh`, `doctor_tailscale_access.sh`,
- `bootstrap_ubuntu_nvidia.sh`, `doctor_ubuntu_nvidia.sh`,
- `preflight_go2_ethernet.sh`,
- tutorial completo de Ubuntu 22.04 Desktop nativo,
- guia de base fria y migracion,
- guia diaria de ROS, Gazebo y `rosbag2`,
- guia separada de Windows + WSL2,
- arbol comun separado de `PRIVADO/`.

## No cerrado todavia

- DDS real de laboratorio,
- validacion efectiva de GUI y GPU en el host final,
- Tailscale autenticado si no se proporciona `TAILSCALE_AUTHKEY`,
- `run_hw_release.sh`,
- adaptadores reales `Go2W` y `D1`,
- contratos finales externos.

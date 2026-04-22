# Documentacion

## Secciones vivas

- [Arquitectura](architecture/01_system_architecture.md): decisiones tecnicas y contratos
- [Operaciones](operations/01_installation.md): instalacion, bring-up y validacion
- [Inventario Ubuntu nativo](operations/08_ubuntu_native_stack_inventory.md): paquetes, imagenes, repos externos y piezas del host vacio
- [Estado](status/README.md): control resumido de lo desarrollado y lo pendiente
- [Gobernanza](governance/README.md): ramas, promociones, GHCR y calidad
- [Usuario](usuario/README.md): tareas manuales, bloqueos y tutoriales que dependen de ti

## Ruta publica recomendada para Ubuntu nativo

1. [10 Ubuntu 22.04 Desktop nativo](usuario/10_Ubuntu_22_04_Desktop_nativo.md)
2. `./scripts/update_host_repos.sh`
3. `./scripts/doctor_bootstrap_ready.sh`
4. [13 ROS2 Gazebo rosbag](usuario/13_ROS2_Gazebo_rosbag.md)
5. [14 Nav2 y simulacion local](usuario/14_Nav2_y_simulacion_local.md)

## Legacy

La etapa anterior basada en `WSL2 + Ubuntu 24.04 + ROS 2 Jazzy` queda congelada en [legacy/README.md](legacy/README.md). No es la referencia oficial para nuevas decisiones de arquitectura.

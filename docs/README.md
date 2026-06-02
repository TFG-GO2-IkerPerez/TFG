# Documentacion

## Secciones vivas

- [Arquitectura](architecture/01_system_architecture.md): decisiones tecnicas y contratos
- [Operaciones](operations/01_installation.md): instalacion, bring-up y validacion
- [Inventario Ubuntu nativo](operations/08_ubuntu_native_stack_inventory.md): paquetes, imagenes, repos externos y piezas del host vacio
- [Estado](status/README.md): control resumido de lo desarrollado y lo pendiente
- [Gobernanza](governance/README.md): ramas, promociones, GHCR y calidad
- [Usuario](usuario/README.md): tareas manuales, bloqueos y tutoriales que dependen de ti
- [Entrega](entrega/00_Indice_memoria_TFG_HRI.md): material de memoria, defensa y evidencias presentables
- [Higiene publica](governance/10_public_repo_hygiene.md): que no debe llegar a GitHub antes de invitar revisores

## Ruta publica recomendada para profesores

1. [README principal](../README.md)
2. [Estado actual](status/CURRENT_STATUS.md)
3. [Catalogo de acciones HRI](usuario/19_Catalogo_acciones_HRI.md)
4. [Asistente proactivo y grafo HRI](usuario/22_Asistente_proactivo_y_grafo_HRI.md)
5. [Contratos, mocks y robot real](usuario/21_Contratos_mocks_y_robot_real.md)
6. [Demo voz simulacion profesores](usuario/18_Demo_voz_simulacion_profesores.md)
7. [Indice de memoria y defensa](entrega/00_Indice_memoria_TFG_HRI.md)

## Ruta publica recomendada para Ubuntu nativo

1. [10 Ubuntu 22.04 Desktop nativo](usuario/10_Ubuntu_22_04_Desktop_nativo.md)
2. `./scripts/update_host_repos.sh`
3. `./scripts/doctor_bootstrap_ready.sh`
4. [13 ROS2 Gazebo rosbag](usuario/13_ROS2_Gazebo_rosbag.md)
5. [14 Nav2 y simulacion local](usuario/14_Nav2_y_simulacion_local.md)

## Ruta publica recomendada para demo sin robot

1. [18 Demo voz simulacion profesores](usuario/18_Demo_voz_simulacion_profesores.md)
2. En Ubuntu local: `./scripts/run_voice_nav2_demo.sh --backend whisper`
3. Abrir `http://127.0.0.1:8000/demo`
4. Compartir navegador + RViz2 + Gazebo
5. En Windows solo validacion HRI: `.\scripts\run_voice_demo.ps1 -Backend whisper`

## Legacy

La etapa anterior basada en `WSL2 + Ubuntu 24.04 + ROS 2 Jazzy` queda congelada en [legacy/README.md](legacy/README.md). No es la referencia oficial para nuevas decisiones de arquitectura.

# Documentacion

## Secciones vivas

- [Arquitectura](architecture/01_system_architecture.md): decisiones tecnicas y contratos
- [Seguridad de movimiento real](architecture/06_real_movement_safety.md): StopMove, allowlist, dedupe y freshness del Go2 (P0)
- [Fases de seguridad del robot real](architecture/07_real_safety_phases.md): twist_mux, move relativo, interlock, SLAM y percepcion (P1-P3)
- [Guards de estado del robot real](architecture/08_real_safety_state_guards.md): salud, enlace, rate limiter y guards diferidos (P4-P5)
- [Experiencia HRI en simulacion](architecture/13_simulation_hri_experience.md): politica orbital-first, inventario inicial, recuperacion de cobertura, D1 simulado y limites sim-to-real
- [Politica de observacion](architecture/15_perception_observation_policy.md): camara orbital, LiDAR horizontal, rescans y giro solo como fallback
- [D1 solo simulacion](architecture/16_d1_simulation_only.md): frontera permanente entre mock y hardware real
- [Catalogo de objetos simulados](architecture/17_simulation_object_catalog.md): clases YOLO, escenarios, SDF y limites de evidencia
- [Modelo semantico local](architecture/14_semantic_model_evaluation_and_release.md): v8 en activacion operativa protegida, siempre no actuante
- [Estado pre-laboratorio Go2](status/11_pre_laboratory_state_2026-07-14.md): limites reales, gates y secuencia presencial read-only
- [Caracterizacion estatica Go2](status/12_go2_lab_static_characterization_2026-07-16.md): evidencia saneada de la primera sesion read-only
- [Validacion en laboratorio (P0-P5)](operations/09_go2_real_safety_lab_validation.md): checklist turnkey para validar la seguridad real con el robot
- [Operaciones](operations/01_installation.md): instalacion, bring-up y validacion
- [Inventario Ubuntu nativo](operations/08_ubuntu_native_stack_inventory.md): paquetes, imagenes, repos externos y piezas del host vacio
- [Estado](status/README.md): control resumido de lo desarrollado y lo pendiente
- [Gobernanza](governance/README.md): ramas, PRs, GHCR y calidad
- [Usuario](usuario/README.md): tareas manuales, bloqueos y tutoriales que dependen de ti
- [Entrega](entrega/00_Indice_memoria_TFG_HRI.md): material de memoria, exposicion tecnica y evidencias presentables
- [Higiene publica](governance/10_public_repo_hygiene.md): que no debe llegar a GitHub antes de invitar revisores

## Ruta publica recomendada para revision externa

1. [README principal](../README.md)
2. [Estado actual](status/CURRENT_STATUS.md)
3. [Catalogo de acciones HRI](usuario/19_Catalogo_acciones_HRI.md)
4. [Asistente proactivo y grafo HRI](usuario/22_Asistente_proactivo_y_grafo_HRI.md)
5. [Supergrafo HRI y utilidades de simulacion](usuario/37_Supergrafo_HRI_y_utilidades_simulacion.md)
6. [Contratos, mocks y robot real](usuario/21_Contratos_mocks_y_robot_real.md)
7. [Demo voz simulacion](usuario/18_Demo_voz_simulacion.md)
8. [Indice de memoria](entrega/00_Indice_memoria_TFG_HRI.md)

## Ruta publica recomendada para Ubuntu nativo

1. [10 Ubuntu 22.04 Desktop nativo](usuario/10_Ubuntu_22_04_Desktop_nativo.md)
2. `./scripts/update_host_repos.sh`
3. `./scripts/doctor_bootstrap_ready.sh`
4. [13 ROS2 Gazebo rosbag](usuario/13_ROS2_Gazebo_rosbag.md)
5. [14 Nav2 y simulacion local](usuario/14_Nav2_y_simulacion_local.md)

## Ruta publica recomendada para demo sin robot

1. [36 Centro de Control TFG](usuario/36_Centro_Control_TFG.md)
2. En Ubuntu local: `./scripts/tfg_control_center.sh`
3. Abrir `http://127.0.0.1:8010/control`
4. Lanzar escenario y visualizadores desde la web
5. En Windows solo validacion HRI: `.\scripts\run_voice_demo.ps1 -Backend whisper`

## Legacy

La etapa anterior basada en `WSL2 + Ubuntu 24.04 + ROS 2 Jazzy` queda congelada en [legacy/README.md](legacy/README.md). No es la referencia oficial para nuevas decisiones de arquitectura.

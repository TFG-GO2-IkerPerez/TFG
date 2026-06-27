# Roadmap maestro del TFG

## Fecha de corte

Estado revisado el **2026-06-26**.

## Resumen ejecutivo honesto

- Windows ya esta validado para `dev`, `voice`, `sim` y `release`.
- El bloqueo Git del repo oficial quedo cerrado; el diff material entre ramas de trabajo y `main` ya es gobernable.
- El simulador oficial inmediato sigue siendo el stack mock contractual.
- El runner mock ya no es base minima: ahora existen campanas versionadas, metricas, diagnostico y bundle.
- El bloque de voz queda integrado con TurtleBot3/Nav2: la base se mueve en Gazebo y vision/ArUco/brazo quedan como interfaces mock visibles y sustituibles.
- Ubuntu 22.04 nativo ya no esta solo "preparado": queda con base fria portable, orquestador caliente, ROS base, Gazebo, `rosbag2`, Nav2/MoveIt/ArUco, doctors y bundle.
- La seguridad Go2 real P0-P5 ya esta integrada en `main` como software
  offline/gated; sigue fuera de cierre la validacion fisica de parada, sensores,
  `api_id`, mapa real y D1.

## Fase actual

Fase actual: **banco funcional HRI + Nav2 validado en simulacion ROS sobre Ubuntu
nativo, con `lab_discovery` scan-first para laboratorio abierto, percepcion
YOLO26 preparada offline y capas Go2 reales P0-P5 sin validacion fisica todavia**.

Esto significa:

- el flujo HRI temprano ya es repetible;
- el stack produce campanas mock, metricas y bundles;
- el cierre serio inmediato del host nativo ya esta hecho y es migrable;
- el siguiente cierre serio esta en laboratorio: confirmar DDS real, firmware,
  sensores, parada fisica y micro-movimiento con rosbag antes de cualquier
  publisher real.


### Checkpoint 2026-06-26

- `lab_discovery` pasa smoke end-to-end: bloqueo pre-scan, reconocimiento 360,
  inventario de objetos, aclaracion ordinal y navegacion sobre objeto descubierto.
- `validate_hri_offline_release.sh` pasa como gate agregado sin robot ni GUI.
- El contrato de inventario en modo hardware exige detecciones localizadas y
  validadas antes de habilitar acciones HRI sobre objetos.
- La migracion a portatil nuevo queda como hito operativo controlado por Git,
  base fria y gates de aceptacion.

## Matriz por host

| Host | `dev` | `voice` | `sim` | `release` | `hw` |
| --- | --- | --- | --- | --- | --- |
| Windows | Validado | Validado | Validado | Validado | No homologado |
| Ubuntu 22.04 nativo | Validado base | Validado con gateway/ROS | Validado con Gazebo/Nav2 headless | Preparado por scripts | Preparado offline; pendiente fisica |

## Fases reales

### F0. Base Docker, GHCR y wrappers

- Estado: **completada**
- Evidencia: `validate_repo`, `validate_ghcr_release`, login GHCR correcto, imagenes locales y publicadas.

### F1. Flujo HRI temprano

- Estado: **usable e integrado con navegacion real en simulacion**
- Evidencia: parser, supervisor, `TaskManager`, gateway de texto/audio, endpoint `/api/action-contract`, campania `voice_simulation_audio_demo`, tests en verde.
- Acciones nuevas: `go_to_pose`, `return_home`, `patrol_route`, `take_snapshot`, `approach_marker`, `inspect_marker`, `pick_marker_object` y comandos basicos D1 mock.

### F2. Simulador contractual inmediato

- Estado: **usable y ampliado**
- Ya implementado:
  - campanas `baseline_contract`, `voice_text_smoke`, `voice_audio_smoke`, `safety_confirmation`, `state_regression`, `mock_end_to_end`, `voice_simulation_audio_demo`
  - informes `var/mock_reports/latest.json`
  - validacion de `command_log.jsonl`
  - validacion de actividad persistida
- Sigue pendiente:
  - ampliar dataset de prompts reales si hace falta
  - usarlo contra futuros backends reales sin romper contrato

### F3. Release consumible

- Estado: **usable**
- Evidencia: GHCR publico e interno, `validate_ghcr_release` y consumo desde host limpio.

### F4. Higiene Git y publicacion oficial

- Estado: **cerrada**
- Evidencia: publicacion oficial saneada y diff material controlado entre ramas de trabajo y `main`.

### F5. Ubuntu nativo, ROS base y host visual

- Estado: **cerrada para uso base y migracion portable**
- Ya implementado:
  - `scripts/usb/tfg-cold-ssh.sh`
  - `scripts/usb/tfg-cold-start-v2.sh`
  - `base fria/00-preparar-acceso.sh`
  - `base fria/01-instalar-stack-tfg.sh`
  - `scripts/tfg_ubuntu_workstation.sh`
  - `bootstrap_native_tfg.sh`
  - `update_host_repos.sh`
  - `source_ros_env.sh`
  - `doctor_bootstrap_ready.sh`
  - `bootstrap_ubuntu_tailscale.sh`
  - `doctor_tailscale_access.sh`
  - `bootstrap_ubuntu_nvidia.sh`
  - `doctor_ubuntu_nvidia.sh`
  - `preflight_go2_ethernet.sh`
  - `rosbag_record.sh`
  - `rosbag_info.sh`
  - `rosbag_play.sh`
  - tutorial `10_Ubuntu_22_04_Desktop_nativo.md`
  - guia `13_ROS2_Gazebo_rosbag.md`
- Sigue pendiente:
  - login Tailscale si no se proporciona `TAILSCALE_AUTHKEY`
  - activacion NVIDIA real cuando el host no arranque con `nomodeset`
  - validacion en una maquina final con GPU sana
  - prueba fisica de Go2 conectado por Ethernet

### F6. Adaptadores reales `Go2W` y `D1`

- Estado: **Go2 preparado offline/gated; D1 pendiente de interfaz real**
- Ya implementado para Go2:
  - routing `StopMove`/`Move` por allowlist,
  - dedupe de `StopMove`,
  - freshness de odometria,
  - `twist_mux`, micro-move capado y obstacle interlock,
  - `Go2SlamAdapter` por enum cerrado,
  - percepcion como observacion,
  - `MotionSafetyGate` con health/link/rate/geofence/mode/localization guards,
  - bridge supervisado sin publicacion peligrosa por defecto.
- Pendiente fisico:
  - confirmar `api_id` y topics del firmware real,
  - medir latencia P95 de parada,
  - validar sensores y geofence en zona real,
  - activar publishers solo con flags y evidencia presencial.
- D1 sigue pendiente de interfaz real MoveIt/D1 validada.

### F7. Contratos finales externos

- Estado: **pendiente**
- Condicion de entrada: adaptadores reales minimos funcionando.

### F8. Simulacion ampliada y herramientas de robotica

- Estado: **banco integrado validado funcionalmente en host personal en modo headless**
- Alcance previsto:
  - `nav2` para planificar y ejecutar rutas sobre mapa
  - `MoveIt` para agarre basico y posicionamiento del brazo
  - `Aruco` para percepcion simplificada mediante marcadores visuales
  - `slam-toolbox`
- Ya preparado:
  - `bootstrap_ubuntu_robotics_tools.sh`
  - `doctor_ubuntu_robotics_tools.sh`
  - `smoke_ubuntu_gui_local.sh`
  - `smoke_nav2_sim.sh`
  - `smoke_moveit_basic.sh`
  - `smoke_aruco_basic.sh`
  - `install_ubuntu_desktop_launchers.sh`
  - `run_voice_nav2_demo.sh`
  - `configure_ros_sim_network.sh`
  - `doctor_gazebo_factory_service.sh`
  - `smoke_voice_nav2_motion.sh`
  - `smoke_voice_nav2_contract.sh`
- Evidencia del 2026-05-26:
  - factory Gazebo inserta modelos: `PASS`
  - objetivo de inspeccion Nav2: `1.377 m` de desplazamiento medido
  - patrulla de alto nivel y recogida ArUco mock: `PASS`
  - avance manual tras preempcion: `0.482 m` de desplazamiento medido
- Politica de host: esta fase se hara en Ubuntu nativo, no en Windows como camino principal.
- Integracion con voz ya probada en simulacion: movimientos basicos, `go_to_pose`, `return_home` y `patrol_route` se mapean a Gazebo/Nav2; vision y D1 siguen explicitamente en mock.

### F9. Observabilidad y evidencia para memoria

- Estado: **base profesional ya implementada, no madura del todo**
- Ya implementado:
  - `run_id`
  - `command_id`
  - `mode`
  - duraciones por etapa
  - `/api/metrics`
  - `/api/diagnostics/summary`
  - `/api/diagnostics/bundle/latest`
  - `inventory_tfg_stack`
  - `doctor_tfg_host`
  - `collect_diagnostics`
- Sigue pendiente:
  - decidir si mas adelante conviene Prometheus real
  - ampliar metricas si aparecen nuevos backends o hardware

## Que se puede usar ya

- `validate_repo` en Windows
- `validate_mock_campaigns` en Windows
- `collect_diagnostics` y `doctor_tfg_host`
- bundles `latest.zip`
- tutorial Ubuntu completo
- guia diaria de ROS, Gazebo y `rosbag2`
- estrategia host clara:
  - Windows para mock y release
  - Ubuntu nativo para ROS grafico, Gazebo, `rosbag2` y laboratorio

## Que no esta cerrado todavia

- DDS real en red de laboratorio
- `run_hw_release.sh`
- publisher fisico Go2 habilitado y D1 real
- evidencia fisica de robot
- salida por altavoz interno del Go2 si se decide integrar y validar ese canal
- adaptador real Go2/D1 validado fisicamente, mapa pequeno de laboratorio y evidencia de parada real
- navegacion real en mapa pequeno de laboratorio

## F10. Asistente general de laboratorio

- Estado: **cerrado offline; pendiente validacion fisica y con usuarios**
- Cambio de enfoque: el TFG pasa de robot para tareas de seguridad a asistente HRI generalista para personas no expertas.
- Ya implementado:
  - `config/hri/proactive_assistant_graph.json`
  - `/api/assistant-graph`
  - `/api/assistant-suggestions`
  - `/api/dialogue-turn`
  - `/api/dialogue-state`
  - `/api/dialogue-reset`
  - `/api/dialogue-execute`
  - `/api/runtime-contract`
  - `/api/semantic-frame-schema`
  - `/api/hri-contract-audit` con readiness y cobertura de playbooks
  - TTS con Piper local como unica voz automatica (sin fallback al navegador); si Piper no da audio se muestra texto
  - reglas iniciales para botella, pelota, marcador, boton y desconocido
  - tests HTTP para bloqueos y candidatos de dialogo
  - smoke `smoke_hri_coverage_matrix.sh` para impedir objetos o contingencias sin escenario ejecutable
  - lifecycle acotado de sesiones y `smoke_hri_session_lifecycle.sh`
  - corpus de lenguaje no experto y `smoke_hri_utterance_eval.sh`
  - gate agregado `validate_hri_offline_release.sh`
- Sigue pendiente:
  - altavoz Go2 solo si se valida un canal real seguro
  - ampliar objetos o contratiempos solo ante casos de uso nuevos
  - evaluacion con usuarios no expertos

## Orden de trabajo recomendado

1. seguir iterando en Windows con campanas mock y bundles,
2. mantener la Ubuntu nativa con `update_host_repos.sh` y `doctor_bootstrap_ready.sh`,
3. validar localmente `rviz2`, `gazebo/gz` y `rosbag2`,
4. usar `tfg_ubuntu_workstation.sh validate` y `smoke --headless` como rutina de host,
5. validar en maquina nueva con mejor GPU si se necesita mejor experiencia grafica,
6. ejecutar primero `docs/operations/09_go2_real_safety_lab_validation.md` en
   `audit_log`,
7. solo despues llevar el stack a publisher Go2 real, mapa real y D1.

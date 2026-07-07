# Current Status

## Fecha de corte

Estado revisado el **2026-06-26**.


## Checkpoint validado 2026-06-26

- `lab_discovery` queda validado como flujo scan-first de laboratorio abierto:
  antes del reconocimiento 360 se bloquean acciones sobre objetos; despues del
  scan se publica inventario, se resuelven objetos repetidos por aclaracion y se
  ejecuta navegacion sobre `object_id` exacto.
- El gate offline `validate_hri_offline_release.sh` paso en Ubuntu nativo con
  evidencia en `var/hri_offline_release/20260626-202228`.
- El contrato de inventario paso en modo hardware simulado con 8 detecciones
  localizadas y validadas (`scan_ready=True`).
- La suite focal de percepcion, scan-first y YOLO26 offline paso con 56 tests.
- La migracion al nuevo portatil queda preparada con
  `scripts/export_ubuntu_migration_manifest.sh` y
  `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`; Windows queda como
  cliente SSH/RDP/navegador, no como entorno de desarrollo.

## Punto de inflexion actual

- La linea publica `main` representa el cierre estable de la fase sin robot real
  y la preparacion offline de seguridad para Go2 real: Centro de Control, HRI
  por grafo cerrado, simulacion Gazebo/Nav2/RViz, seguridad fail-closed en
  `/cmd_vel_safe`, mocks de vision/brazo, runtime real auditado y capas Go2
  P0-P5 validadas por tests offline.
- El robot real sigue separado por perfiles: `HARDWARE_SAFE_LAB` permite
  observabilidad, voz, camara, rosbag y parada; cualquier movimiento fisico
  requiere gates presenciales, flags explicitos y validacion del canal de
  parada.
- La integracion Go2 real incorporada a `main` no declara capacidad fisica
  validada: por defecto usa transporte auditable/gated, enruta parada a
  `StopMove`, bloquea acciones fuera de perfil y exige validar `api_id`, topics,
  sensores y latencias con el robot antes de activar publishers reales.
- La politica de voz queda fijada: Piper local es el backend TTS por defecto; si
  no esta disponible, la interfaz conserva texto visible sin activar voz del
  navegador automaticamente.
- El criterio operativo actual es conservar `main` como base reproducible,
  mantener `privado/` fuera de Git y usar ramas cortas auditadas para cualquier
  capacidad nueva que cambie movimiento real, percepcion fisica o brazo D1.

## Resumen ejecutivo

- Fase actual: **Ubuntu nativo personal cerrada como workstation ROS/simulacion portable sin hardware real**.
- Ubuntu nativo en `/home/tfgold/TFG/TFG` queda como entorno canonico permanente: desarrollo, ROS, Gazebo, RViz, smokes y validacion se hacen alli por SSH o sesion remota. Windows queda congelado como cliente SSH/visor remoto; no se continua el flujo Docker/WSL salvo excepcion explicita y acotada.
- El runner mock ya cubre campanas base y ampliadas.
- El gateway ya expone metricas y diagnostico.
- El repo ya genera bundles auditables para host y stack.
- El arranque de Ubuntu nativo queda reducido a `base fria/00-preparar-acceso.sh` + `base fria/01-instalar-stack-tfg.sh`.
- La validacion Linux ya tiene cierre agrupado con `tfg_ubuntu_workstation.sh validate`.
- Ubuntu nativo ya tiene `rviz2`, `gazebo/gz`, `rosbag2`, Nav2, MoveIt, ArUco y launchers como base publica.
- la fase `voz + nav2 + simulacion local` queda validada funcionalmente en el host personal: el gateway ejecuta ordenes ROS y el desplazamiento se mide en `/odom`.
- el alcance previsto de esa fase ya queda explicitado: `nav2` sobre mapa, marcadores `Aruco` para percepcion simplificada y `MoveIt` para agarre basico.
- NVIDIA y Tailscale quedan contemplados con politica segura: no GRUB, no reinicio, auth key opcional y `WARN/PENDING` cuando dependan de hardware/login.
- Go2 por Ethernet queda documentado y automatizado con preflight de interfaz, IP temporal, CycloneDDS y descubrimiento ROS2.
- La demo de voz sin robot queda reforzada con pantalla `/demo`, escenario semantico abierto y estable de Gazebo, configuracion RViz, contrato ampliado de acciones, endpoint `/api/action-contract`, backends `mock`, `whisper` y `openai`, y adaptador ROS TurtleBot3/Nav2.
- La base se mueve realmente en Gazebo mediante `/cmd_vel` y Nav2; camaras, ArUco y D1 se representan mediante topics ROS mock sustituibles por la futura integracion hardware.
- La simulacion incorpora geofence software, velocity clamp para comandos manuales, abort prioritario a zona segura y una ruta de zonas peligrosas con dwell-time.
- Seguridad Nav2 redundante (fail-closed): toda velocidad pasa por `Nav2/adaptador -> /cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe -> robot`; el robot solo se suscribe a `/cmd_vel_safe`, de modo que sin monitor no hay movimiento. Un filtro keepout de costmap replica el limite del geofence dentro de Nav2: un `NavigateToPose` directo fuera del area segura es rechazado por Nav2 aunque se salte la capa HRI. Verificado por `scripts/smoke_nav2_safety_layers.sh` (icono `V2 25`) y por `tests/test_nav2_safety_config.py`.
- La UI canonica es el Centro de Control (`/control`, icono `V2 00`): cola de ordenes server-side, chips clicables de siguientes acciones, confirmacion/descarte por voz y microfono por pulsacion (click-to-talk). `/demo` queda como panel HRI avanzado interno (iconos `V2 23`/`V2 24`).
- La interfaz y los launchers incorporan parada extrema directa: `/api/emergency-stop`, boton rojo en `/demo` e icono de escritorio `V2 05 PARADA EXTREMA`, separados del abort a zona segura.
- La consola `/demo` incorpora una banda operativa unica y prominente enlazada
  al flujo real: `LISTO`, `ESCUCHANDO`, `INTERPRETANDO`,
  `ESPERANDO CONFIRMACION`, `EJECUTANDO`, `BLOQUEADO` y `EMERGENCIA`.
- El `Timeline operativo` de `/demo` presenta cada evento auditado con estado,
  secuencia confirmada, accion, fuente, modo, hora, duracion y enlaces a
  payload/audio cuando existen.
- La simulacion integrada usa `rmw_cyclonedds_cpp`, dominio `42` y reglas multicast UFW limitadas a la interfaz activa para que RViz y herramientas abiertas despues del launcher descubran el grafo.
- Gazebo y Nav2 ya usan un gemelo geometrico coherente: `config/gazebo/tfg_semantic_lab.world`, SDF generado con perimetro fisico y `config/maps/tfg_semantic_demo.yaml` comparten el catalogo de zonas/geofence.
- `lab_semantic` queda definido como escenario principal abierto para HRI, voz, objetos y recorridos guiados. Las paredes/obstaculos centrales que no aportaban semantica se han retirado de este mapa para no convertir fallos de planificacion en fallos aparentes del asistente. Las pruebas de pasillos, recovery y costmaps se mantienen separadas en `lab_obstacles` y `lab_stress`.
- El gemelo incorpora objetos conversacionales simples pero reconocibles
  (`bottle_green`, `ball_orange`, `box_blue`, `button_red`) como composiciones
  SDF locales, sin Blender ni descargas en runtime; sus visuales son
  sustituibles por modelos reales del laboratorio sin cambiar contratos HRI.
- baseline estable actual etiquetada como `baseline-hri-demo-ok-2026-05-30` sobre el estado validado del asistente HRI, contrato auditado, simulacion y laboratorio seguro.

## Ya usable

- texto determinista con backend `mock` y audio real local con backend `faster_whisper`,
- demo visual guiada en `http://127.0.0.1:8000/demo`,
- lanzador unico `run_voice_demo` con selector `mock|whisper|openai`,
- lanzador Ubuntu `run_voice_nav2_demo.sh` para panel de voz + TurtleBot3 + Nav2 + RViz2 + Gazebo,
- iconos de escritorio `V2 ...` instalables con `install_v2_visualizacion_desktop.sh` o `make voice-nav2-desktop`, sustituyendo los iconos antiguos de la pila anterior,
- accesos directos de visualizacion independientes: abrir RViz2, abrir Gazebo cliente, abrir ambos visualizadores y ejecutar parada extrema sin cerrar la demo,
- accesos directos de utilidad `V2`: regenerar mundo/mapa, abrir `config/maps` y abrir `config/gazebo`,
- el lanzador de simulacion valida que TurtleBot3 publique `/odom`, que el robot consuma `/cmd_vel_safe` y que el collision_monitor publique esa cadena antes de declarar la demo lista; ademas rechaza un segundo arranque si ya hay un `gzserver` vivo (`--force-clean` para reaprovechar el host),
- escenario visible `config/gazebo/tfg_demo_stations.sdf` con inspeccion critica, carga, recogida, vertido peligroso, objetos interactuables y un obstaculo de recovery aislado; vista `config/rviz/voice_nav2_sim_demo.rviz`,
- mundo base `config/gazebo/tfg_semantic_lab.world` y mapa Nav2 oficial `config/maps/tfg_semantic_demo.yaml`, alineados con el perimetro del geofence y corredores de escape,
- `tools/sim_world_generator.py` ya genera escenarios versionados sin GUI: `lab_basic`, `lab_semantic`, `lab_obstacles`, `lab_interaction`, `lab_discovery` y `lab_stress`; el default de producto del Centro de Control es `lab_discovery`, mientras `lab_semantic` queda como mapa conocido tecnico,
- `run_voice_nav2_demo.sh --scenario lab_*` genera assets runtime aislados en `var/generated_scenarios/<scenario>/`, alinea Gazebo/Nav2/RViz y evita modificar la referencia versionada; el icono `V2 22 Elegir escenario simulacion` expone el selector en escritorio,
- etiquetas RViz compactas y estratificadas por capa (`station`, `object`, `obstacle`) para evitar solapes; los nombres largos quedan en `/api/environment` y `config/maps/tfg_semantic_demo_metadata.json`, y `test_sim_visualization_contract.py` valida longitud y separacion visual,
- perfil RViz automatico para renderer software `config/rviz/voice_nav2_sim_demo_software.rviz`, con camaras mock visibles y sin mapas raster incompatibles con `llvmpipe`,
- smoke `smoke_voice_nav2_motion.sh` para verificar voz/texto -> HRI -> ROS -> Gazebo mediante desplazamiento bidimensional medible en `/odom`,
- smoke `smoke_voice_nav2_contract.sh` para verificar camaras mock, D1 mock, navegacion nombrada, patrulla y recogida sobre ArUco mock,
- smoke `smoke_voice_nav2_action_catalog.sh` para auditar todas las acciones permitidas de `/api/action-contract`,
- smoke `smoke_voice_nav2_object_goals.sh` para verificar que los objetos interactuables del grafo (`botella`, `pelota`, `caja`, `boton`) se traducen a metas Nav2 de observacion alcanzables; la regresion repliega a zona segura entre objetos para no convertir el test de catalogo en una ruta estrecha entre obstaculos ya inspeccionados,
- smoke `smoke_tfg_semantic_world.sh` para validar que los escenarios SDF y mapas semanticos se generan sin GUI y que `lab_semantic` conserva rutas abiertas,
- smoke `smoke_voice_nav2_stress.sh` para verificar geofence, abort prioritario, saturacion de ordenes, objetivo encerrado, tipos ROS estandar y `rosbag2`,
- preflight de TurtleBot3 endurecido: acepta `/odom` por publisher activo y `/cmd_vel` por subscriber activo para evitar falsos negativos de `ros2 topic echo` durante discovery DDS lento,
- endpoint de entorno vivo `/api/environment` + `/api/update-environment` visible en la demo web,
- nodos opcionales no lanzados por defecto: `active_exploration_node` y `circuit_analyzer_node`,
- estrategia sim-to-real inyectable con `TFG_TARGET_MODE=SIMULATION|HARDWARE`; el modo `HARDWARE` usa `UnitreeRealRuntime` con perfiles y flags explicitos,
- modo `Go2 laboratorio seguro` preparado: `run_go2_lab_safe_voice.sh` arranca voz/observabilidad con `TFG_TARGET_MODE=HARDWARE` y `TFG_GO2_REAL_MOTION_ENABLE=0`, bloqueando movimiento real por defecto,
- contrato sim-to-real separado en perfiles: `SIMULATION`, `HARDWARE_SAFE_LAB`, `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y `HARDWARE_FULL_LAB`, expuesto en `/api/action-contract` y `/api/lab-plan`,
- comandos de laboratorio real pequenos ya se parsean (`avanza 20 centimetros`, `retrocede diez centimetros`, `gira izquierda 15 grados`) y se pueden habilitar en micro-lab con `TFG_GO2_REAL_MOTION_ENABLE=1` y transporte auditado,
- generador de marcadores/checklist `scripts/prepare_go2_lab_safe_assets.sh` preparado para ArUco 23, 32 y 40,
- auditor estatico `scripts/go2_lab_static_readiness.sh` preparado para la primera conexion real: red, CycloneDDS, topicos, nodos, TF, camara, lidar, estado y canales candidatos, sin publicar movimiento,
- especificacion fisica inicial versionada en `config/lab/go2_lab_micro_area.yaml`,
- documento de frontera sim-to-real `docs/usuario/21_Contratos_mocks_y_robot_real.md`: contratos de voz, mocks ROS, interfaces observadas del Go2, opciones manuales/graficas y criterios para micro-movimiento real,
- nuevo enfoque de producto definido: asistente robotico generalista de laboratorio, no robot centrado en seguridad; el runtime activo usa orquestador conversacional cerrado por grafo, sin modelo real controlando el robot,
- grafo HRI proactivo versionado en `config/hri/proactive_assistant_graph.json`, expuesto por `GET /api/assistant-graph` y consultable con `POST /api/assistant-suggestions`,
- `DialogueManager` inicial implementado: `POST /api/dialogue-turn`, `GET /api/dialogue-state` y `POST /api/dialogue-reset` mantienen contexto de sesion, distinguen objetos y proponen o bloquean acciones sin ejecutar ROS directamente,
- `POST /api/dialogue-execute` cierra el handoff seguro desde conversacion a runtime: exige candidato esperado y confirmacion explicita, reutiliza `/api/text-command`, consume el candidato tras ejecutar y rechaza replay accidental,
- el dialogo ya diferencia affordances basicas: empujar botella queda bloqueado, empujar pelota se convierte en candidato acotado, tocar marcador queda bloqueado hasta validar D1 y `prepara brazo` ya no se confunde con `stop`,
- el dialogo ya conserva candidato multi-turno: `confirmo` reevaluara la accion pendiente y `cancela` limpia estado sin ejecutar ROS,
- el grafo HRI ya cubre objetos generales de laboratorio: caja, persona y obstaculo, con bloqueos explicitos para transporte sin D1, foto/seguimiento sin consentimiento y empuje de obstaculos,
- endpoint `/api/assistant-capabilities` anadido como matriz viva de capacidades: cruza grupos HRI, acciones ROS, perfiles `SIMULATION/HARDWARE` y affordances por objeto,
- smoke rapido `scripts/smoke_hri_baseline.sh` anadido para congelar la base HRI sin arrancar Gazebo/Docker: valida contrato, grafo formal, capacidades, dialogo y bloqueo de hardware seguro,
- `scripts/smoke_hri_baseline.sh` ahora imprime progreso por paso, duracion, timeout configurable con `TFG_SMOKE_STEP_TIMEOUT` y logs bajo `var/baseline_smoke/`, evitando smokes silenciosos o aparentemente colgados,
- `recomiendame una tarea` ya responde segun perfil activo: en simulacion propone tareas visuales/Nav2 y en `HARDWARE_SAFE_LAB` recomienda solo observabilidad, snapshot, rosbag y parada,
- `config/hri/proactive_assistant_graph.json` ya expone los estados formales del supergrafo HRI (`asking_goal`, `understanding_task`, `object_reached`, `recovering`, `emergency_stopped`, etc.) con alias a los estados operativos estables y un `formal_state_model` validado por tests,
- el dialogo ya distingue preguntas de capacidades y recomendaciones sobre objetos concretos: `que hago con la botella` usa affordances de botella y no cae en recomendacion generica,
- `/api/dialogue-turn`, `/api/dialogue-state` y la UI muestran `formal_state` ademas de `graph_node`, separando estado HRI defendible de nodo operativo interno,
- la memoria corta de sesion ya permite seguimientos pronominales seguros: `busca la botella verde` + `empujala` conserva objeto y bloquea por affordance,
- la ontologia HRI ahora incluye zonas semanticas (`safe_zone`, `charging_station`, `inspection_zone`) con affordances propias y tests,
- anadido `scripts/smoke_hri_contract_integrity.sh` para auditar ejemplos de voz, perfiles por modo, grupos cerrados y affordances del grafo HRI,
- anadido `scripts/smoke_hri_dialogue_scenarios.sh` para validar flujos multi-turno del orquestador por grafo sin usar LLM real,
- anadido `scripts/smoke_hri_dialogue_handoff.sh` para validar candidato conversacional, confirmacion explicita, consumo anti-replay y bloqueo de movimiento en `HARDWARE_SAFE_LAB`,
- el grafo HRI ya declara contratiempos cerrados (`marker_not_visible`, `zone_occupied`, `object_unreachable`, `low_perception_confidence`, `emergency_or_user_discomfort`) y el dialogo los transforma en bloqueos explicados con alternativas seguras,
- `emergency_or_user_discomfort` activa `safety_lock` persistente en la sesion: nuevas ordenes fisicas quedan rechazadas hasta `cancela`, `reinicia conversacion` o consulta de estado/parada de solo lectura,
- `/api/dialogue-turn` y `/api/dialogue-state` exponen `next_step_options`: opciones estructuradas de siguiente paso con `id`, tipo, frase cargable, estado habilitado y motivo, para que la UI guie sin interpretar texto libre,
- el dialogo entiende peticiones de alternativas (`que alternativas seguras tengo`, `que puedo hacer ahora`) y responde con opciones seguras segun objeto activo o bloqueo de emergencia,
- la sesion HRI ya mantiene `active_task` y `recent_tasks`: una tarea como `busca la botella verde` queda viva, un seguimiento como `empujala` reutiliza el contexto y un `cancela` cierra la tarea como `cancelled`,
- cada turno expone `semantic_frame`: frame cerrado con intencion, objeto, accion solicitada, si requiere movimiento/contacto/percepcion, riesgo y contrato de ejecucion; esto permite explicar que el runtime no depende de un LLM controlador,
- `/api/hri-contract-audit` expone una auditoria viva de acciones por matriz completa de perfiles (`simulation`, `lab_safe`, `lab_micro`, `lab_mapped`, `lab_arm`, `lab_full`), matriz de affordances por objeto y cobertura de ejemplos/perfiles,
- la auditoria HRI ya cubre tambien los grupos cerrados del grafo (`conversation`, `read_only`, `base_motion`, `perception`, `manipulation`, `safety`) y detecta referencias fantasma,
- `/api/lab-interaction-kit` expone el kit fisico portable recomendado para laboratorio real: objetos, clase HRI, fase de uso, comandos de voz, acciones iniciales y acciones futuras tras validacion,
- `/api/lab-session-checklist` expone la sesion Go2 real guiada por fases: red/DDS, panel seguro, observabilidad sin movimiento, dialogo con objetos portables y micro-movimiento habilitable con flag,
- `/api/lab-day-brief` expone el pauta compacto de sesion: comandos de lanzamiento, discurso para revision tecnica, limites duros y primera bateria de frases de voz,
- `/api/lab-voice-cheatsheet` separa frases seguras de laboratorio, frases reconocidas pero bloqueadas y frases solo de simulacion para no mezclar perfiles durante la sesion real,
- `/api/project-framing` expone el reencuadre formal del TFG: asistente HRI generalista, tesis tecnica, argumento para revision tecnica y frontera entre dialogo/control/ejecucion,
- `/api/runtime-contract` expone la inyeccion sim-to-real activa: runtime seleccionado, frontera de seguridad, interfaces ROS mock/Go2 y requisitos pendientes antes de habilitar micro-movimientos reales,
- `/api/semantic-frame-schema` expone el JSON Schema estricto y versionado del router offline; `smoke_hri_semantic_schema.sh` valida frames de conversacion, objetos, contingencia, micro-movimiento simulado y bloqueo hardware seguro sin dependencia externa,
- `/api/simulation-baseline` expone `config/hri/simulation_baseline.json`: stack congelado, escenarios, checklist rapida de regresion, invariantes de seguridad y frontera explicita de no tocar robot real,
- `/api/hri-contract-audit` calcula una matriz de readiness cerrada: exige cobertura por playbook para todas las clases de objeto y contingencias, perfiles para cada accion, ejemplos de voz y grupos HRI sin referencias colgantes; `smoke_hri_coverage_matrix.sh` deja evidencia repetible,
- `tools/export_hri_contract_audit.py --check` exporta esa auditoria sin GUI ni ROS a `var/reports/hri_contract_audit/latest.json` y `latest.md`; el smoke de cobertura la ejecuta para dejar evidencia humana y maquina-legible de acciones, perfiles, objetos y bloqueos,
- `DialogueManager` limita sesiones activas, caduca contexto inactivo y candidatos antiguos, conserva locks de seguridad hasta reset explicito y expone telemetria agregada en `/api/dialogue-session-health`; `smoke_hri_session_lifecycle.sh` valida la politica sin robot,
- `config/hri/non_expert_utterance_corpus.json` separa evaluacion linguistica de playbooks funcionales; `smoke_hri_utterance_eval.sh` exige tasa `1.0` y genera un informe JSON fuera del repo,
- `validate_hri_offline_release.sh` agrupa contratos JSON, `git diff --check`, suite Python, baseline HRI y TTS en un unico gate sin robot ni GUI; deja logs y resumen JSON/TXT bajo `var/hri_offline_release/`,
- `audit_perception_inventory_contract.sh` valida de forma offline el inventario `tfg.perception.inventory.v1`: schema, clases, affordances, restricciones de contacto y scan-first; en `--mode hardware` exige detecciones localizadas y validadas antes de habilitar acciones HRI sobre objetos,
- `validate_hri_offline_release.sh` ya no lanza `pytest tests -q` a ciegas: usa scope rapido por defecto, salida `-vv`, `--maxfail=1`, `--durations=20`, `TFG_RELEASE_PYTEST_TIMEOUT`, `TFG_RELEASE_STEP_TIMEOUT` y latido configurable con `TFG_RELEASE_HEARTBEAT_SECONDS` para evitar ejecuciones silenciosas o colgadas; `TFG_RELEASE_PYTEST_SCOPE=all` queda disponible para auditoria completa,
- `run_voice_nav2_demo.sh` compara la huella del codigo fuente con el label `io.tfg.source-fingerprint` de `tfg/robot-release:local`; reconstruye automaticamente el gateway si la imagen falta o esta obsoleta y evita respuestas ROS parciales por reutilizar contratos antiguos,
- el rebuild automatico diario reutiliza `tfg/robot-app-dev:local` mediante `build_docker_stack.sh --release-only`, conserva el fallback a cadena completa en instalacion fria y publica latidos configurables mientras Docker trabaja,
- `.dockerignore` excluye credenciales locales (`.env`, claves y secretos) y metadatos privados de agentes del contexto Docker release,
- los tests del gateway quedan forzados por defecto a modo offline (`VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0`); `test_voice_gateway_api.py` completo se ha medido en Windows con 81 tests en 4.76 s, evitando ejecuciones de 40+ min por heredar modo ROS,
- `go2_lab_day.sh session` exige el gate HRI offline antes de preflight Ethernet/CycloneDDS, readiness real read-only y panel seguro; `run_go2_lab_safe_voice.sh` tambien lo ejecuta por defecto si se invoca directamente,
- `scripts/smoke_go2_lab_safe_rehearsal.sh` valida sin robot que el perfil `HARDWARE_SAFE_LAB` expone checklist/kit y mantiene bloqueados los micro-movimientos reales,
- `scripts/smoke_lab_voice_cheatsheet.sh` valida que las frases de laboratorio seguro, bloqueadas y solo-simulacion siguen alineadas con el parser y `SafetySupervisor`,
- `scripts/smoke_runtime_contract.sh` valida sin robot los perfiles `SIMULATION`, `HARDWARE_SAFE_LAB`, `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y `HARDWARE_FULL_LAB`; los perfiles finales se pueden activar por flags o directamente con `TFG_TARGET_MODE=HARDWARE_FULL_LAB`, y el runtime acepta comandos auditados sin enviar hardware por defecto,
- `UnitreeRealRuntime` blinda tambien el salto de `audit_log` a `ros2_topic`: exige `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`, `TFG_GO2_GATE_REPORT_PATH` con todos los gates fisicos en `PASS` y el bridge fijo `/tfg/go2/high_level_command`; rechaza topics vendor directos,
- `HARDWARE_FULL_LAB` arma capacidades finales para sesiones supervisadas, pero el `SafetySupervisor` sigue exigiendo confirmacion humana para movimiento base real incluso cuando la distancia sea corta y pase los limites de simulacion,
- el contrato ROS `SubmitHighLevelCommand` transporta `confirmation_count` y los resultados devuelven `required_confirmations`/`confirmations_provided`; el brazo real requiere doble confirmacion y una unica confirmacion queda pendiente por politica,
- la zona real inicial del Go2 pasa a un geofence manual de unos 3 x 3 m, con subzona central de 1.2 x 1.2 m para los primeros micro-movimientos; si el laboratorio permite mas espacio, se mide y se actualiza el mapa/geofence antes de activar navegacion real,
- `scripts/go2_lab_day.sh` unifica la jornada real en subcomandos seguros: `prepare`, `rehearsal`, `assets`, `preflight`, `static-readiness`, `voice`, `session`, `status` y `stop`,
- las recomendaciones proactivas (`que puedes hacer`, `recomiendame una tarea`) ya priorizan objetos simples del kit portable (`cubo blando`, `pelota`, `cono`) frente a tareas amplias de simulacion,
- las referencias ambiguas (`eso`, `alli`, `cogelo`, `haz algo con eso`) ya pasan a clarificacion segura antes de cualquier accion fisica: el asistente pide objeto/color/marcador/zona y ofrece foto o etiqueta,
- la ontologia HRI incluye `tool/herramienta` para objetos duros o cortantes: inspeccion/foto si, uso/agarre/empuje no hasta validar D1/MoveIt,
- la ontologia HRI ya cubre un kit portable para laboratorio de robotica, sin asumir equipamiento especial del aula: `ball`, `soft_object`, `cone`, `bottle`, `cup`, `box`, `tool`, `marker`, `person` y `unknown`,
- `soft_object` permite un candidato de empuje suave acotado como futura micro-interaccion real, mientras `cup`, `bottle`, `cone`, `tool` y `tray` bloquean contacto o desplazamiento por fragilidad, referencia visual, herramienta o carga inestable,
- anadidas contingencias cerradas `object_fallen` y `spill_risk`: el asistente bloquea movimiento/contacto y propone foto, marcador, parada o alternativa segura,
- anadido `config/hri/dialogue_playbooks.json` como banco ejecutable de conversaciones esperadas para usuarios no expertos; cubre capacidades, botella, pelota, boton, caja, objeto desconocido, zonas, confirmacion/cancelacion, parada, contratiempos y perfil hardware seguro,
- los playbooks HRI cubren todas las clases de objeto declaradas en el grafo (`bottle`, `ball`, `marker`, `button`, `box`, `person`, `obstacle`, `unknown`, `charging_station`, `safe_zone`, `inspection_zone`) con al menos un turno ejecutable,
- `/api/dialogue-playbooks` expone ese banco para que la interfaz o herramientas de exposicion puedan listar conversaciones soportadas sin leer archivos internos,
- la consola `/demo` muestra las conversaciones probadas y permite cargar la primera frase de cada playbook en el flujo de previsualizacion,
- `/demo` y el Centro pueden mostrar respuesta proactiva; el Centro usa Piper local como voz automatica y mantiene texto visible si no hay audio,
- `/demo` incorpora modo exposicion local para compartir pantalla con menos ruido: conserva voz, decision, seguridad, runtime, capacidades y comandos criticos,
- `/demo` incorpora selector visible de perfil (`SIMULATION`, `LAB_SAFE`, `LAB_MICRO`, `HARDWARE`) como filtro/lectura operativa; no cambia variables de entorno ni habilita hardware por si mismo,
- `/api/action-availability` y su panel en `/demo` convierten el contrato de acciones en una matriz operativa por perfil: disponible, gated, pendiente, bloqueado o documentado; el filtro `LAB_SAFE` muestra lectura/parada permitidas y movimiento/navegacion/brazo bloqueados; cada accion incluye guia de operador con riesgo, requisitos, siguiente paso y frase de voz sugerida,
- `/api/operator-launchers` y el bloque `Herramientas operativas y laboratorio` de `/demo` exponen de forma viva los accesos V2, comandos de RViz/Gazebo, smokes, auditorias, mapas, logs, parada extrema y perfil Go2 seguro sin permitir ejecucion shell desde el navegador,
- roadmap final del nuevo enfoque versionado en `docs/usuario/23_Roadmap_final_asistente_laboratorio.md`,
- documento `docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md` preparado para documentar tecnicamente como el robot parece inteligente manteniendo acciones cerradas y auditables,
- repositorio publico endurecido para revision tecnica: `.gitignore` bloquea tooling privado de IA/caches locales, `AGENTS.md` deja de formar parte del arbol versionado y `scripts/audit_public_repo.sh` queda como auditoria previa a invitar revision tecnica,
- nuevos iconos de escritorio de laboratorio: `TFG Go2 Lab Voz Segura` y `TFG Go2 Lab STOP`,
- icono V2 adicional `V2 21 Go2 Static Readiness` para ejecutar la auditoria estatica sin movimiento desde el escritorio Ubuntu,
- preempcion segura en el adaptador: una orden manual o un nuevo objetivo cancela el objetivo Nav2 incompatible antes de ejecutarse,
- backend ASR opcional `openai` mediante `VOICE_GATEWAY_TRANSCRIBER=openai`,
- salida hablada del asistente preparada con Piper local (`VOICE_GATEWAY_TTS_BACKEND=piper`) como opcion offline; el Centro de Control no usa fallback automatico de navegador para evitar voces duplicadas,
- backend ASR local `faster-whisper` mediante `--backend whisper`; el backend `mock` queda para texto/smokes y la interfaz indica que no transcribe el microfono,
- campanas mock versionadas,
- campania `voice_simulation_audio_demo` para sesion tecnica sin robot,
- campania `voice_visual_demo_text` para validar backends no mock sin audio sintetico,
- contrato de acciones de voz/simulacion en `/api/action-contract`,
- acciones nuevas: `patrol_hazardous_zones`, `emergency_abort_to_safe_zone`, `inspect_hazard_zone`, `go_to_charging_station`, `explore_environment`, `find_visual_target` y `report_status`,
- catalogo publico de acciones en `docs/usuario/19_Catalogo_acciones_HRI.md`,
- adaptador visible `turtlebot_hri_adapter`: HRI ejecutada -> `/cmd_vel` (filtrado por `nav2_collision_monitor` a `/cmd_vel_safe`, lo unico que escucha el robot) o Nav2 `NavigateToPose`,
- `TaskManager` desacoplado mediante `HardwareRuntime`,
- `validate_repo` y `validate_ghcr_release`,
- `inventory_tfg_stack`, `doctor_tfg_host` y `collect_diagnostics`,
- bundles `var/diagnostics/bundles/latest.zip`,
- `source_ros_env.sh` y helpers `rosbag2`,
- `tfg_ubuntu_workstation.sh setup|validate|smoke|all`,
- `tfg_control_center.sh` como entrada grafica local para simulacion, modo Go2 seguro y panel tecnico,
- Centro de Control Web local disponible en `http://127.0.0.1:8010/control`: selecciona escenarios `lab_*`, lanza/parar simulacion, abre Gazebo/RViz2/rqt como ventanas nativas, controla modo Go2 seguro, muestra consola HRI con microfono/transcripcion/respuesta hablada Piper-only, accion actual, fase real y siguientes opciones, y centraliza parada roja, logs, procesos, doctors, smokes, diagnostico y evidencias,
- el Centro incorpora la **Brujula de Mision**: grafo contextual guiado servido por `/api/control/action-context`, con backend como fuente de verdad, pocas opciones visibles por nodo, breadcrumbs persistentes, bloqueos plegados, iconos SVG por tipo de accion, region `aria-live` y foco al cambiar de contexto,
- las sugerencias `suggested_next_actions` del runtime se resuelven en el Centro como chips de siguiente paso: los ids conocidos cargan frases cerradas y previsualizables; los ids abstractos o futuros quedan visibles como chips informativos deshabilitados para evitar que parezcan ordenes ejecutables sin contrato,
- nuevo contrato runtime `/tfg/hri/action_state` (`std_msgs/msg/String` JSON) expuesto por el gateway en `/api/runtime/action-state` y `/api/runtime/events`; la UI usa ese estado para no anunciar finalizacion antes de `completed` y para bloquear ordenes normales durante `navigating`/`dwell`,
- el Centro de Control reconcilia estados obsoletos al arrancar: si `state.json` dice que habia runtime activo pero no hay procesos/gateway/herramientas vivas, vuelve a `IDLE` para evitar bloqueos tras reinicios o cierres bruscos,
- el Centro registra las herramientas nativas abiertas desde la UI y permite cerrarlas desde la misma interfaz o durante teardown al cambiar entre simulacion y robot real,
- el panel real del Centro permite armar `HARDWARE_SAFE_LAB`, `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y `HARDWARE_FULL_LAB` con confirmaciones explicitas; los modos con movimiento no se activan por defecto y siguen dependiendo de las barreras del runtime,
- el paquete de evidencia del Centro puede incluir doctors/smokes seleccionados y un `diagnostics.json` de Git, Docker, ROS graph y variables clave,
- el panel tecnico del Centro permite editar de forma allowlistada `ROS_DOMAIN_ID`, `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`, `ROS_LOCALHOST_ONLY`, `TFG_TARGET_MODE`, escenario/backend por defecto e interfaz Go2; esa configuracion se aplica a nuevos procesos lanzados por el Centro,
- el Centro ya puede iniciar/parar `rosbag2` con presets cerrados (`simulation_core`, `go2_observability`, `all`) y registra la grabacion como proceso supervisado,
- Fase A de mejoras HRI de simulacion integrada: la simulacion puede ejecutarse con `TFG_SIM_PERMISSIVE=1` por defecto para evitar confirmaciones/geofence bloqueantes durante demos, sin afectar a `HARDWARE_*`,
- el parser entiende mas variantes de usuario no experto para objetos, zonas, marcas, pinza y brazo; las frases de acercamiento a objetos conocidos resuelven a coordenadas reales del catalogo semantico simulado,
- el Centro ya no depende de una botonera masiva: las acciones se eligen desde el grafo contextual y el catalogo completo queda como detalle tecnico plegado,
- la previsualizacion del dialogo vuelve a ser texto-only: no dispara TTS automatico antes de que el usuario confirme o exista resultado de ejecucion,
- las cartas de accion del grafo no adelantan el contexto por si solas: solo cargan/previsualizan la orden; el salto a `en_zona`, `cerca_objeto`, `cerca_marca`, `brazo` o `detenido` se consolida cuando llega telemetria runtime `phase=completed`,
- `bootstrap_ubuntu_tailscale.sh`, `doctor_tailscale_access.sh`,
- `bootstrap_ubuntu_nvidia.sh`, `doctor_ubuntu_nvidia.sh`,
- `preflight_go2_ethernet.sh`,
- `configure_ros_sim_network.sh` y `doctor_gazebo_factory_service.sh`,
- tutorial completo de Ubuntu 22.04 Desktop nativo,
- guia de base fria y migracion,
- guia diaria de ROS, Gazebo y `rosbag2`,
- guia separada de Windows + WSL2,
- repo publico separado de credenciales, caches y tooling local no versionado.

## No cerrado todavia

- DDS real de laboratorio,
- mapa real del laboratorio y geofence fisico medido,
- adaptador de movimiento Unitree real homologado,
- canal de parada hardware real validado fisicamente con el supervisor,
- validacion visual final de GUI/GPU en la maquina que se vaya a usar en la exposicion,
- Tailscale autenticado si no se proporciona `TAILSCALE_AUTHKEY`,
- `run_hw_release.sh`,
- adaptadores reales `Go2W` y `D1`,
- contratos finales externos.

## Evidencia de validacion de simulacion

Validacion offline actual ejecutada en Ubuntu nativo por SSH el **2026-06-15**,
sin robot real ni GUI:

- `.venv/bin/python -m pytest tests -q --maxfail=1 --durations=20`:
  `PASS`, 506 tests en 19.16 s; el test mas lento fue
  `test_non_expert_utterance_corpus_passes_offline_router` con 3.19 s.
- `.venv/bin/python -m compileall -q ros2_ws/src/apps/control_center/control_center
  tests tools scripts`: `PASS`.
- `.venv/bin/pre-commit run --all-files`: `PASS` (`black`, `flake8`,
  YAML/XML, whitespace y conflictos).
- `python3 -m pytest tests/test_action_context.py tests/test_control_action_panel.py
  tests/test_control_center.py -q`: `PASS`, 23 tests y 1 skip en 0.30 s con
  el Python del sistema; la suite completa se valida con `.venv`.
- `scripts/smoke_go2_real_safety_offline.sh`: `PASS`, 161 tests de seguridad
  Go2 real offline/gated en 1.59 s.
- `scripts/audit_public_repo.sh`: `PASS`; sin rutas privadas de IA, `.env`,
  builds ROS, logs, bags ni patrones basicos de secretos versionados.
- `scripts/audit_repository_structure.sh`: `PASS`; incluye `bash -n` de 148
  scripts shell.
- `scripts/audit_docs_links.sh`: `PASS`.
- `scripts/validate_hri_offline_release.sh`: `PASS`; evidencia ignorada bajo
  `var/hri_offline_release/20260615-161044/`.
- Historico: Windows/local se uso como comprobacion previa del mismo cambio: `pytest tests`
  `PASS`, 506 tests en 15.30 s; `pre-commit`, `node --check control.js`,
  `audit_docs_links.sh` y `audit_public_repo.sh` tambien pasaron.

Ejecutada en Ubuntu nativo por SSH el **2026-06-18**, sin robot real:

- `.venv/bin/python -m pytest tests -q --maxfail=1 --durations=20`: `PASS`, 562 tests en 16.20 s.
- `run_voice_nav2_demo.sh --backend mock --headless --no-browser --scenario lab_semantic --rebuild-gateway`: `PASS`; Gazebo, TurtleBot, Nav2, escenario/mapa semanticos alineados, topics visuales y gateway HTTP arrancados. Ultimo log validado: `var/voice_nav2_demo/20260618-190514`.
- `smoke_hri_guided_routes.sh`: `PASS`; recorridos `guided_objects` y `guided_capabilities` completados con Nav2 real, pausas `awaiting_choice`, agarre D1 mock, empuje suave mock, foto, pulsado, marcador 23, objetivo amarillo, carga y retorno seguro.
- `smoke_voice_nav2_object_goals.sh`: `PASS`; botella verde, pelota naranja, caja azul y boton rojo se traducen a metas Nav2 de observacion alcanzables y se repliegan de forma controlada.
- `smoke_voice_nav2_stress.sh`: `PASS`; tipos ROS estandar, geofence bloqueado en gateway antes de ROS, abort prioritario con retorno medido, objetivo encerrado fallando limpiamente, racha contradictoria con `409 runtime_busy` para ordenes normales y prioridad final, y `rosbag2` en `var/rosbags/20260618-191143-stress`.
- `smoke_tfg_control_center.sh`: `PASS`; `/control` lanza simulacion, valida contratos, arranca rosbag, para limpio y deja el runtime sin procesos residuales.
- `smoke_tfg_semantic_world.sh`: `PASS`; mundo abierto con 8 estaciones, 1 obstaculo de recovery, 4 objetos SDF locales y perimetro fisico alineado con geofence, generable sin GUI.
- `pre-commit run --all-files`: `PASS` tras aplicar formato Black automatico en `supervisor.py` y `turtlebot_sim_adapter.py`.

La comprobacion anterior valida backend y simulacion. La apertura visual de RViz/Gazebo y el uso del microfono deben hacerse en el escritorio Ubuntu mediante `V2 00 Centro de Control`; la ruta directa `V2 23 Demo voz real avanzada` queda como herramienta tecnica de compatibilidad.

Para la sesion con robot real sin mapa, la ruta preparada es `TFG Go2 Lab Voz Segura`: valida voz, contrato, camara y observabilidad, pero bloquea cualquier movimiento real hasta que exista contrato Unitree/parada/mapa.

Antes de esa sesion, la ruta estatica recomendada es `./scripts/go2_lab_static_readiness.sh --interface enp2s0`. Su aceptacion no exige que todos los topicos existan: exige que el host use CycloneDDS, no tenga `ROS_LOCALHOST_ONLY=1`, deje evidencia de lo exportado por el Go2 y no publique movimiento real.
- `config/lab/go2_real_adapter_contract.json` formaliza la frontera fisica: solo lectura por defecto, canales candidatos sin publicar directamente, perfiles reales con flags explicitos y gates presenciales obligatorios; `validate_go2_real_adapter_contract.sh` impide activar un puente no revisado,
- `go2_lab_static_readiness.sh` consume ese manifiesto como fuente unica para inspeccionar observabilidad y candidatos de control; no conserva listas Bash paralelas ni publica en el Go2,
- `go2_lab_gate_evidence.sh` registra sesiones presenciales append-only y exige testigo + ruta existente para cualquier `PASS`; sus informes nunca habilitan publishers ni movimiento,
- `record_go2_lab_observability.sh` construye la bag real desde los topicos visibles de solo lectura del manifiesto; excluye candidatos de control por construccion y ofrece `--dry-run`,
- `go2_physical_stop_protocol.json` formaliza tres capas de parada y deja claro que aborto UI/script host no equivale a E-stop fisico; su checklist no publica ROS ni activa control,
- `go2_lab_readiness_report.sh` genera un informe unico de readiness Go2 que combina contrato protegido, protocolo de parada, gates, sesiones y bloqueo explicito de movimiento fisico,
- `config/hri/project_phase_matrix.json` deja auditado el cierre offline del HRI y mantiene las fases fisicas como `BLOCKED_PHYSICAL` hasta evidencia presencial; `tools/audit_hri_project_phases.py --check` valida rutas, endpoints, comandos con subcomando y exporta `var/reports/hri_phase_audit/latest.json|md`,
- `config/hri/non_expert_user_study_protocol.json` y `prepare_hri_user_study_pack.sh` dejan lista la evaluacion de usuarios no expertos sin robot fisico ni movimiento real,
- `tools/analyze_hri_user_study.py` convierte resultados anonimos del estudio en metricas y umbrales reproducibles para la memoria final,
- `docs/entrega/` contiene indice de memoria, contribuciones con evidencias y pauta de entrega tecnica; `audit_final_delivery_pack.sh` lo valida dentro del baseline,
- `docs/entrega/03_Diagramas_arquitectura_HRI.md` deja cerrada la explicacion visual de la arquitectura: flujo de voz a ROS, supergrafo de estados, frontera sim-to-real, `LLM opcional` y bloqueo `physical_motion_allowed=false`,
- `docs/entrega/04_Cierre_simulacion_sin_robot.md` declara cerrada la fase sin robot real con evidencia actual: release offline `20260531-130114`, demo headless `20260531-130331` y rosbag stress `20260531-130742-stress`,
- `scripts/README.md`, `docs/governance/09_script_catalog_and_layout.md` y `audit_repository_structure.sh` documentan la organizacion de scripts y evitan mover rutas publicas sin wrappers de compatibilidad,

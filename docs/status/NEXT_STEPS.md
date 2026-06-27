# Next Steps

## Prioridad inmediata

1. abrir el icono `V2 00 Centro de Control` en el escritorio Ubuntu: es la UI canonica (`/control`, 8010) para simulacion y robot real seguro; desde ahi se lanza el escenario y se da voz/texto,
2. dejar visibles RViz2/Gazebo junto al Centro de Control (el panel `/demo` en 8000 es avanzado interno, iconos `V2 23`/`V2 24`),
3. tener visible el boton rojo `PARADA ROJA`/`PARADA EXTREMA` y explicar que no planifica ruta nueva; recordar que `estado`, `para` y `emergencia` pasan siempre aunque haya una accion en curso,
4. mostrar `V2 14 Regenerar mundo y mapa` si se quiere mostrar que el escenario SDF/mapa no depende del editor grafico,
5. mostrar `/api/action-contract` y `var/mock_reports/latest.json`,
6. explicar que la base ejecuta objetivos Nav2 en Gazebo a traves de la cadena fail-closed `/cmd_vel -> collision_monitor -> /cmd_vel_safe -> robot` con keepout de geofence en costmap; la UI canonica es el Centro de Control (`/control`, icono `V2 00`) y `/demo` es panel avanzado interno; camaras/ArUco/D1 siguen siendo interfaces ROS mock sustituibles,
7. usar Ubuntu nativo como entorno canonico permanente; Windows queda solo como cliente SSH/visor remoto y no se retoma Docker/WSL salvo excepcion explicita,
8. mantener la Ubuntu nativa con `./scripts/update_host_repos.sh`,
9. validar a diario con `./scripts/tfg_ubuntu_workstation.sh validate`, `./scripts/validate_hri_offline_release.sh` y `./scripts/audit_perception_inventory_contract.sh --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8`; antes de presentar, anadir `./scripts/smoke_voice_nav2_contract.sh`, `./scripts/smoke_voice_nav2_action_catalog.sh` y `./scripts/smoke_voice_nav2_stress.sh`,
10. para Go2 por cable, ejecutar `./scripts/preflight_go2_ethernet.sh --interface <iface>`; por defecto asigna `192.168.123.51/24` al PC y comprueba `192.168.123.18` y `192.168.123.161`,
11. ejecutar `./scripts/go2_lab_static_readiness.sh --interface <iface>` o el icono `V2 21 Go2 Static Readiness` antes de abrir voz contra hardware,
12. abrir `TFG Go2 Lab Voz Segura` o `./scripts/run_go2_lab_safe_voice.sh --backend whisper --interface <iface>` para probar voz/contrato sin movimiento real,
13. generar e imprimir marcadores/checklist con `./scripts/prepare_go2_lab_safe_assets.sh --open`,
14. explicar contratos/mocks con `docs/usuario/21_Contratos_mocks_y_robot_real.md`,
15. explicar el nuevo enfoque generalista con `docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md`, `http://127.0.0.1:8000/api/assistant-graph` y `http://127.0.0.1:8000/api/hri-contract-audit`,
16. explicar el roadmap final con `docs/usuario/23_Roadmap_final_asistente_laboratorio.md`,
17. mantener Piper local como voz automatica del Centro; si Piper no devuelve audio, mostrar texto sin activar fallback del navegador,
18. probar el motor proactivo con `POST /api/dialogue-turn`: `empuja la botella verde`, `empuja la pelota naranja`, `confirmo`, `cancela`, `toca la etiqueta 32`, `recoge la caja azul`, `coge el destornillador`, `haz algo con eso`, `saca foto a la persona`, `la persona ha dado permiso`, `inspecciona el obstaculo`, `prepara brazo`,
19. probar que los comandos de micro-movimiento se reconocen: por defecto quedan bloqueados en `HARDWARE_SAFE_LAB`, y en una sesion presencial se habilitan con `TFG_GO2_REAL_MOTION_ENABLE=1`,
20. validar visualmente la **Brujula de Mision** en Ubuntu con el Centro abierto:
    pocas opciones por nodo, breadcrumbs, bloqueos plegados, foco accesible,
    parada roja y avance de contexto solo cuando el runtime emite `completed`,
21. enriquecer `suggested_next_actions` desde el adaptador ROS con destino/objeto
    especifico cuando exista telemetria suficiente; el Centro ya resuelve ids
    conocidos a frases cerradas y deja ids abstractos como chips informativos,
22. pasar a DDS real, robot, `MoveIt` util sobre brazo y percepcion con ArUco real.


## Cambio de host canonico

La prioridad operativa pasa a preparar un portatil Ubuntu mas moderno para evitar
los limites de CPU/GPU/llvmpipe del host actual. El cambio se hace solo por Git,
base fria y gates de aceptacion:

```bash
cd ~/TFG/TFG
./scripts/export_ubuntu_migration_manifest.sh
```

Guia canonica: `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`.
Windows queda congelado como entorno de desarrollo y se usa solo como cliente
SSH/RDP/navegador salvo excepcion tecnica concreta.

## Ruta 100%: entorno aleatorio, pre-reconocimiento y robot real

Estado actual:

- `lab_discovery` ya modela el uso objetivo: laboratorio abierto sin paredes
  internas, objetos cercanos generados por semilla y reconocimiento 360 antes
  de interactuar.
- El adaptador simulado publica `/tfg/perception/detections` y el gateway lo
  expone como `/api/perception/inventory` y `/api/environment`.
- El Centro de Control muestra inventario reconocido para que el usuario sepa
  que puede pedir tras explorar.

Fases incrementales:

1. **Inventario dinamico completo en HRI**:
   - pasar el inventario percibido al `DialogueManager`;
   - soportar aclaraciones por color, posicion, cercania e indice;
   - bloquear ejecucion si hay dos objetos indistinguibles;
   - pruebas: dos pelotas, dos botellas, objeto desconocido y objeto con baja
     confianza.
2. **Affordances sobre instancia descubierta**:
   - `push_object` sobre pelota descubierta;
   - `grasp_object` sobre botella descubierta como mock/D1 futuro;
   - `press_button` sobre boton descubierto;
   - `take_snapshot` e `inspect` sobre cualquier objeto validado;
   - las acciones deben usar `object_id` activo, no coordenadas estaticas.
3. **Percepcion real sustituible**:
   - crear nodo `perception_yolo26_node`, obligatorio en perfiles hardware;
   - entrada: imagen RGB y, si existe, depth/lidar;
   - salida: mismo JSON de `/tfg/perception/detections`;
   - primer modelo recomendado: YOLO26n; YOLO26s solo si la latencia real lo
     permite;
   - ArUco queda para zonas fijas/calibracion/botones, no para pelota.
4. **Mapa local reconocido del laboratorio real**:
   - arrancar en zona segura;
   - giro 360 lento;
   - registrar objetos, distancia y bearing;
   - construir geofence local simple del cuadrado libre;
   - no aceptar navegacion si el objeto no fue validado visualmente y por
     distancia.
5. **Navegacion local sin mapa fijo**:
   - aproximacion por objetivo percibido con margen conservador;
   - collision monitor y clamp como autoridad;
   - abort siempre disponible;
   - registrar rosbag de percepcion, odom, tf, action_state y comandos.
6. **Robot real progresivo**:
   - `HARDWARE_SAFE_LAB`: solo lectura, camara, rosbag, parada;
   - `HARDWARE_MICRO_LAB`: giro/avance muy corto tras gates;
   - `HARDWARE_MAPPED_LAB`: aproximacion a objeto reconocido dentro del cuadrado;
   - `HARDWARE_FULL_LAB`: brazo/Go2 completo solo con evidencias presenciales.

Tareas paralelas para Claude/otro agente:

- mejorar primitivas SDF de objetos simples sin introducir meshes externos;
- preparar `perception_yolo26_node` como paquete de produccion obligatorio para
  perfiles hardware; el backend fake queda limitado a tests y simulacion;
- extender el grafo HRI con seleccion de instancia descubierta;
- ampliar evaluaciones de frases: "la pelota de la izquierda", "la botella mas
  cercana", "el boton rojo", "ese objeto";
- crear smokes de ciclo completo: explorar -> detectar -> aclarar -> elegir ->
  ejecutar affordance -> reportar resultado;
- documentar el protocolo fisico de laboratorio abierto: medidas, objetos
  permitidos, operador, parada, zonas prohibidas y rosbag minimo.

## Bloque tecnico inmediato

- ejecutar campanas, release, bundles y smokes en Ubuntu nativo como ruta canonica,
- conservar scripts Windows solo como legado/contingencia tecnica, no como flujo diario,
- usar `run_voice_nav2_demo.sh` cuando se quiera mostrar simulacion real en RViz/Gazebo,
- ejecutar `configure_ros_sim_network.sh --auto` una vez por host o tras cambiar de interfaz para permitir descubrimiento CycloneDDS de RViz en el dominio de simulacion,
- usar `voice_simulation_audio_demo` como campania especifica de voz/simulacion,
- usar `voice_visual_demo_text` cuando el backend ASR sea `whisper` u `openai`,
- conservar `validate_repo` como validacion base,
- usar `validate_mock_campaigns` para la pasada amplia,
- usar `doctor_bootstrap_ready.sh` como validacion Linux corta,
- usar `rosbag_record.sh`, `rosbag_info.sh` y `rosbag_play.sh` como capa minima de evidencia ROS en Ubuntu,
- usar `doctor_ubuntu_robotics_tools.sh` y `smoke_nav2_sim.sh` como capa minima de la fase `nav2`,
- usar `doctor_gazebo_factory_service.sh`, `smoke_voice_nav2_motion.sh` y `smoke_voice_nav2_contract.sh` como evidencia del banco integrado,
- usar `smoke_voice_nav2_action_catalog.sh` como auditoria del contrato completo de acciones HRI,
- usar `scripts/emergency_stop_sim.sh` o el icono `V2 05 PARADA EXTREMA` como corte directo durante la demo,
- usar `smoke_tfg_semantic_world.sh` como evidencia de que el SDF, el mapa semantico y el perimetro fisico del geofence se pueden regenerar de forma determinista,
- usar `smoke_voice_nav2_stress.sh` como evidencia de hardening: geofence, abort prioritario medido por `/odom`, saturacion semantica, objetivo inalcanzable y `rosbag2`,
- usar `doctor_ubuntu_nvidia.sh` como evidencia de GPU, aceptando `WARN/PENDING` en equipos con `nomodeset`,
- usar `doctor_tailscale_access.sh` como evidencia VPN, aceptando `WARN/PENDING` si no hay login,
- usar `preflight_go2_ethernet.sh` como evidencia de interfaz Ethernet, CycloneDDS y descubrimiento ROS2 del Go2,
- usar `run_go2_lab_safe_voice.sh` como interfaz de voz en modo hardware bloqueado durante la primera sesion sin mapa,
- usar `stop_go2_lab_safe_voice.sh` como parada del gateway seguro y bridges de camara de esa sesion,
- usar `go2_lab_static_readiness.sh` como auditoria estatica previa a cualquier voz contra hardware; no publica movimiento y deja logs en `var/go2_lab_safe/static_readiness_*`,
- usar `config/hri/proactive_assistant_graph.json` como fuente de verdad para dialogo proactivo, objetos, affordances, bloqueos y sugerencias;
- usar `/api/assistant-graph`, `/api/assistant-capabilities` y `/api/assistant-suggestions` como contrato vivo del orquestador cerrado, sin modelo real en runtime;
- usar `/api/dialogue-turn`, `/api/dialogue-state`, `/api/dialogue-reset` y `/api/dialogue-execute` como capa operativa principal del asistente proactivo; `active_task`, `recent_tasks` y `semantic_frame` son la evidencia de memoria corta, handoff confirmado y router cerrado sin LLM controlador;
- usar `/api/semantic-frame-schema` y `smoke_hri_semantic_schema.sh` como contrato versionado estricto del frame semantico offline;
- usar `/api/runtime-contract` y `smoke_runtime_contract.sh` para demostrar la frontera sim-to-real y el bloqueo fisico por defecto;
- usar `/api/hri-contract-audit` como auditoria de acciones, perfiles y affordances antes de ampliar nuevas capacidades;
- usar `smoke_hri_coverage_matrix.sh` como gate: ninguna clase de objeto, contingencia o accion entra en contrato si queda sin cobertura ejecutable;
- usar `/api/dialogue-session-health` y `smoke_hri_session_lifecycle.sh` para vigilar TTL, capacidad y conservacion de locks durante sesiones largas;
- usar `smoke_hri_utterance_eval.sh` como gate linguistico offline antes de declarar nuevas frases soportadas para usuarios no expertos;
- ejecutar `validate_hri_offline_release.sh` antes de cada sesion ROS o laboratorio; es el gate agregado sin robot ni GUI y deja evidencia bajo `var/hri_offline_release/`;
- entrar al laboratorio con `go2_lab_day.sh session --interface enp2s0`: encadena gate offline, preflight CycloneDDS, readiness solo lectura y panel `HARDWARE_SAFE_LAB` sin habilitar movimiento;
- usar Piper como TTS local recomendado del asistente; evitar el TTS del navegador como fallback automatico para no duplicar voces ni romper el flujo half-duplex; el altavoz del Go2 queda para una fase posterior validada;
- validar TTS con `doctor_ubuntu_tts.sh` y `smoke_tts_gateway.sh`,
- ejecutar `scripts/smoke_hri_baseline.sh` antes de cambios grandes del asistente para asegurar que contrato/dialogo/perfiles siguen estables,
- usar `prepare_go2_lab_safe_assets.sh` para imprimir ArUco 23, 32 y 40 y abrir el checklist de laboratorio seguro,
- usar `doctor_go2_camera_host.sh` como evidencia de que el host Ubuntu tiene la pila Python y RViz para la camara frontal,
- usar `probe_go2_observability.sh` como evidencia de si el host recibe o no TF, odometria, IMU, estado y video reales del Go2,
- mantener bundle y metricas como evidencia minima.

## Bloque de laboratorio inmediato

- host Ubuntu nativo ya preparado y estable,
- GUI local lanzable desde los iconos de escritorio `V2`; volver a comprobarla en la maquina/pantalla de la sesion tecnica,
- primera bag `rosbag2` grabada y reproducida,
- preflight DDS ejecutado,
- interfaz de CycloneDDS fijada si hace falta,
- `ROS_LOCALHOST_ONLY` desactivado,
- host-only de camara Go2 preparado,
- primera validacion real del camino nativo.
- no activar movimiento desde voz hasta validar canal de parada real, adaptador Unitree y zona fisica despejada.
- preparar una zona fisica marcada de unos 3 x 3 m; al principio usar solo una subzona central despejada para camara, estado, snapshot, rosbag y bloqueo de micro-movimientos reconocidos.
- mantener separadas las rutas: `SIMULATION` para Gazebo/Nav2 amplio, `HARDWARE_SAFE_LAB` para lectura real, `HARDWARE_MICRO_LAB` para 20 cm / 15 grados con flag explicito, `HARDWARE_MAPPED_LAB` para mapa real y `HARDWARE_ARM_LAB` para D1.

## Siguiente frontera tecnica tras esta simulacion

- sustituir camaras mock por topicos reales `sensor_msgs/msg/Image` del Go2 o RealSense;
- sustituir D1 mock por pipeline MoveIt/D1 cuando el otro TFG entregue interfaz estable;
- convertir `explore_environment` de ruta semantica mock a Frontier-Based Exploration real con `slam_toolbox`;
- convertir `find_visual_target` de objetivo amarillo mock a OpenCV/ArUco/camara real con actualizacion dinamica del entorno;
- activar `active_exploration_node` solo cuando el mapa SLAM y los TF `map -> odom -> base_link` sean estables;
- activar `circuit_analyzer_node` solo cuando exista camara calibrada y transformacion de camara a `map`;
- conectar `UnitreeRealRuntime` al puente Go2/D1 validado con revision tecnica antes de usar `TFG_GO2_COMMAND_TRANSPORT=ros2_topic` contra hardware; incluso entonces exigir `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`, `TFG_GO2_GATE_REPORT_PATH` completo y `/tfg/go2/high_level_command` como bridge fijo;
- ampliar el `DialogueManager` con mas objetos generales solo si aportan valor practico al kit portable; priorizar objetos simples y robustos (`pelota`, `cubo blando`, `cono`, `caja ligera`) frente a objetos sensibles como bandejas cargadas;
- convertir `soft_object` y `cone` en objetivos fisicos recomendados para la primera bateria real: el primero para empuje suave futuro y el segundo como referencia visual/zona, siempre despues de validar parada real;
- definir el adaptador TTS futuro para Piper/eSpeak/altavoz Go2 sin reintroducir voces automaticas no controladas por el runtime;
- ampliar simulacion con objetos generales de laboratorio: botella, pelota, etiqueta, boton y objeto desconocido, cada uno con affordances y bloqueos propios;
- ampliar el router semantico determinista con mas sinonimos, objetos y escenarios multi-turno, manteniendo el grafo como unica fuente de verdad;
- mapear la parada extrema a un canal de seguridad real del Go2/D1 antes de permitir cualquier movimiento hardware;
- mover el geofence de demostracion a limites reales del laboratorio;
- validar que el velocity clamp sea coherente con el centro de masas Go2 + D1 real;
- grabar bags reales con `/tf`, `/odom`, video, estado del robot y comandos HRI.
- revisar `config/lab/go2_real_adapter_contract.json` con revision tecnica antes de implementar cualquier publisher real; completar gates solo con evidencia fisica supervisada,
- declarar nuevos topicos Go2 primero en `config/lab/go2_real_adapter_contract.json`; `go2_lab_static_readiness.sh` los carga desde ese contrato y nunca mantiene una lista paralela ni publica control,
- iniciar cada jornada fisica con `go2_lab_day.sh gates-init`, registrar evidencia mediante `go2_lab_gate_evidence.sh record` y revisar `gates-report`; incluso con todos los gates en `PASS`, el informe solo permite revisar la implementacion del adaptador y no activa publishers,
- grabar la evidencia DDS real con `go2_lab_day.sh record-readonly`; selecciona solo observabilidad visible declarada en el manifiesto y excluye `/arm_Command` y APIs de control,
- generar `go2_lab_day.sh stop-protocol`, identificar la parada fisica/vendor con revision tecnica y no confundir `go2_lab_day.sh stop` con un E-stop fisico homologado,
- ejecutar `go2_lab_day.sh review` antes de cada sesion real para confirmar `physical_motion_allowed=false`, estado de gates y siguiente paso presencial,
- usar `audit_hri_project_phases.sh` para explicar que fases estan cerradas offline y que fases reales siguen bloqueadas por validacion fisica,
- preparar el estudio con `prepare_hri_user_study_pack.sh` y ejecutar sesiones anonimas con 3-5 usuarios no expertos cuando la demo estable este disponible,
- analizar resultados anonimos con `analyze_hri_user_study_results.sh` y usar `analysis.json` como evidencia cuantitativa de usabilidad HRI,
- usar `docs/entrega/01_Contribuciones_y_evidencias.md` como checklist de entrega tecnica y mantenerlo sincronizado con `validate_hri_offline_release.sh`,
- usar `docs/entrega/03_Diagramas_arquitectura_HRI.md` para explicar con diagramas que la simulacion puede moverse en Gazebo/Nav2, pero el Go2 real sigue en `HARDWARE_SAFE_LAB` con `physical_motion_allowed=false`,
- usar `docs/entrega/04_Cierre_simulacion_sin_robot.md` como cierre de objetivo actual; abrir un goal separado cuando vuelva el acceso al Go2 real,
- usar `docs/governance/09_script_catalog_and_layout.md` antes de reorganizar carpetas: primero wrappers y auditoria, despues movimiento fisico de scripts,

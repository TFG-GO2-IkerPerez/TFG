# Stack de voz

## Flujo

```text
Smartphone o navegador
-> UI web
-> FastAPI voice_gateway
-> ASR (mock | faster-whisper | vosk | openai)
-> intent_parser
-> safety_supervisor
-> confirmacion humana en el Centro de Control
-> task_manager
-> ROS service
-> /hri/high_level_command post-seguridad
-> adaptador Go2 visual/Nav2 (Z1 como proxy D1-T simulado) o adaptador hardware posterior de locomoción, sensores y seguridad
-> /cmd_vel
-> nav2_collision_monitor
-> /cmd_vel_safe
-> robot
-> /tfg/hri/action_state
-> Centro de Control
```

El servicio `/hri/submit_high_level_command` es el limite entre lenguaje y ROS.
El orquestador evalua la frase, ejecuta `SafetySupervisor + TaskManager` y solo
publica `/hri/high_level_command` cuando el resultado es ejecutable. El topico
`/hri/execution_result` queda como telemetria de auditoria; la consola no lo usa
para decidir que una tarea ha terminado. La finalizacion real llega desde
`/tfg/hri/action_state`, que emite `dispatching`, `navigating`,
`awaiting_choice`, `completed`, `failed`, `blocked` o `emergency_stopped`
desde el adaptador de simulacion.
El gateway tambien lee el `action_state` embebido en `/tfg/sim_demo/status`
como respaldo de compatibilidad para que la UI no se quede en `idle` si un
cliente DDS entra tarde o pierde el ultimo evento directo.

Ademas del guard de la UI, el gateway aplica un guard de servidor: mientras el
estado runtime real este en una fase ocupada (`accepted`, `dispatching`,
`navigating`, `dwell`, `preempting`), `/api/text-command` rechaza las ordenes
normales con `409 runtime_busy` (motivo, accion en curso y ordenes prioritarias
permitidas en el payload). `estado`, `para` y `emergencia` pasan siempre. Esto
serializa ordenes aunque haya varios clientes web abiertos. El contrato de
listas (acciones largas, prioritarias y fases ocupadas) se publica en
`/api/runtime/policy` y la UI lo consume al cargar para no divergir del
servidor. La UI `/demo` se suscribe al SSE `/api/runtime/events` y libera la
accion en curso por estado ROS real (el guard temporal queda solo como
respaldo); si una orden normal quedo bloqueada por `runtime_busy`, se guarda
como candidata pendiente y se reoferta al terminar, exigiendo previsualizacion
y confirmacion de nuevo. El Centro de Control muestra esa reoferta en la cola
con estado diferenciado y texto operativo: `Revisar` carga/previsualiza la frase
pero no ejecuta ni salta el guard de SafetySupervisor.

CORS del gateway: los origenes permitidos se controlan con
`VOICE_GATEWAY_ALLOWED_ORIGINS` (por defecto solo `127.0.0.1`/`localhost` en
los puertos 8000 y 8010); ya no se usa `*` con credenciales.

## Tecnologias implicadas

- UI web estatica en `voice_gateway/static`
- pantalla de demo guiada en `/demo`
- `FastAPI` para HTTP y subida de audio
- `httpx` para smoke tests y llamadas internas
- `faster-whisper` y `vosk` como backends ASR opcionales
- `openai` como backend ASR cloud opcional mediante `gpt-4o-mini-transcribe` o modelo compatible
- parser por reglas desacoplado del hardware
- supervisor de seguridad
- trazabilidad de eventos y audios en `var/voice_gateway_activity`
- monitor de runtime `/api/runtime/action-state` y `/api/runtime/events`
- adaptador ROS de simulacion `mock_hw.turtlebot_hri_adapter`
- escenario semantico Gazebo y perfil RViz con observabilidad de navegacion

## Archivos principales

- [index.html](../../ros2_ws/src/apps/voice_gateway/voice_gateway/static/index.html)
- [app.js](../../ros2_ws/src/apps/voice_gateway/voice_gateway/static/app.js)
- [styles.css](../../ros2_ws/src/apps/voice_gateway/voice_gateway/static/styles.css)
- [app.py](../../ros2_ws/src/apps/voice_gateway/voice_gateway/app.py)
- [config.py](../../ros2_ws/src/apps/voice_gateway/voice_gateway/config.py)
- [asr.py](../../ros2_ws/src/apps/voice_gateway/voice_gateway/asr.py)
- [activity_store.py](../../ros2_ws/src/apps/voice_gateway/voice_gateway/activity_store.py)
- [parser.py](../../ros2_ws/src/core/intent_parser/intent_parser/parser.py)
- [policies.py](../../ros2_ws/src/core/safety_supervisor/safety_supervisor/policies.py)
- [manager.py](../../ros2_ws/src/core/task_manager/task_manager/manager.py)
- [ros_orchestrator.py](../../ros2_ws/src/core/task_manager/task_manager/ros_orchestrator.py)

## Variables relevantes

- `VOICE_GATEWAY_TRANSCRIBER`
- `VOICE_GATEWAY_LANGUAGE`
- `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`
- `VOICE_GATEWAY_USE_ROS_ORCHESTRATOR`
- `VOICE_GATEWAY_ROS_SERVICE_NAME`
- `VOICE_GATEWAY_FASTER_WHISPER_*`
- `VOICE_GATEWAY_VOSK_*`
- `VOICE_GATEWAY_ACTIVITY_ROOT`
- `VOICE_GATEWAY_TTS_BACKEND`
- `VOICE_GATEWAY_PIPER_COMMAND`
- `VOICE_GATEWAY_PIPER_MODEL`
- `VOICE_GATEWAY_PIPER_CONFIG`

## Estrategia de modelos revisada

Fecha de revision: **2026-05-26**.

La estrategia recomendada es hibrida:

1. `mock` para pruebas reproducibles, CI y demo sin credenciales.
2. `faster-whisper` para ASR local cuando se quiera micro real sin depender de red.
3. `openai` con modelo configurable para demo cloud opcional si hay clave y conectividad.
4. Realtime speech-to-speech y Gemini Live quedan como investigacion futura, no como dependencia de la demo.

Motivo: la parte critica del TFG no es hablar con un chatbot generalista, sino convertir voz en acciones roboticas validadas. Por eso cualquier ASR cloud o normalizador externo futuro nunca debe mandar comandos directos al robot; siempre debe producir texto o JSON que pase por `intent_parser`, `safety_supervisor` y `task_manager`.

### Snapshot de proveedores a vigilar

El listado de modelos cambia por fecha, cuenta y region. En mayo de 2026 hay que mantener los nombres como variables de entorno, no como constantes de arquitectura. Las fuentes publicas verificadas para este criterio son la documentacion de modelos de [OpenAI](https://platform.openai.com/docs/models), las guias de [speech-to-text](https://platform.openai.com/docs/guides/speech-to-text) y [Realtime transcription](https://platform.openai.com/docs/guides/realtime-transcription), y el catalogo de modelos de [Vertex AI/Gemini](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/models).

OpenAI:

- transcripcion HTTP estable/configurable: `VOICE_GATEWAY_OPENAI_TRANSCRIBE_MODEL`;
- salida hablada local recomendada: `VOICE_GATEWAY_TTS_BACKEND=piper`; el Centro de Control no usa `speechSynthesis` como fallback automatico para evitar voces duplicadas o no controladas;
- modelos a vigilar segun disponibilidad real de cuenta/API: `gpt-4o-mini-transcribe`, `gpt-4o-transcribe`, familias `gpt-realtime*` y familias `gpt-audio*`;
- uso recomendado en este TFG: ASR o normalizacion a JSON validado, no actuacion directa.

Gemini:

- modelos Live/Flash a vigilar: Gemini Flash/Live y generaciones nuevas segun disponibilidad de cuenta;
- uso recomendado: prototipo futuro de baja latencia si se necesita streaming real, manteniendo el mismo contrato de seguridad.

Local/offline:

- `faster-whisper` sigue siendo la ruta de contingencia para demo, laboratorio sin internet y reproducibilidad.

## Modos de demo

```powershell
.\scripts\run_voice_demo.ps1
```

Usa `mock`: valida todo de forma reproducible y abre la pantalla visual.

```powershell
.\scripts\run_voice_demo.ps1 -Backend whisper
```

Usa `faster-whisper`: mantiene el mismo panel `/demo`, pero el boton de microfono transcribe audio real localmente. Para una release offline no debe depender de una descarga en caliente: configura `VOICE_GATEWAY_FASTER_WHISPER_MODEL` con una ruta local ya preparada y comprueba `/api/asr/status` antes de la demo. Si el modelo es un identificador como `small`, el gateway bloquea el arranque por defecto para evitar descargas en runtime. `VOICE_GATEWAY_FASTER_WHISPER_ALLOW_MODEL_DOWNLOAD=1` solo debe usarse en una fase de preparacion controlada, no durante una demo critica. En Windows este modo no abre RViz/Gazebo; para eso usa Ubuntu:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper
```

Ese modo abre el perfil por defecto Go2 visual/Nav2/RViz/Gazebo, con el brazo Z1 como proxy D1-T exclusivamente simulado, y conecta la ejecucion confirmada del panel al simulador. TurtleBot3 queda como fallback explicito mediante el perfil `turtlebot_legacy`.

```powershell
$env:OPENAI_API_KEY="<clave>"
.\scripts\run_voice_demo.ps1 -Backend openai
```

Usa transcripcion cloud OpenAI. Solo debe usarse si hay clave, red y cuota; si no, se vuelve a `mock` o `whisper`.

Endpoint de introspeccion ASR:

```text
/api/asr/status
```

Este endpoint no carga modelos ni transcribe audio; solo expone backend activo,
preparacion offline, riesgo de red, configuracion no sensible y frontera de no
actuacion. El Centro de Control lo muestra como "Oido / ASR".

## Contrato de acciones 2026.05

Endpoint de introspeccion:

```text
/api/action-contract
```

Acciones de demo (subconjunto representativo; el catalogo autoritativo son las
28 acciones ejecutables publicadas y auditadas en `/api/action-contract`, que
incluye ademas estacion de carga, patrulla/inspeccion de zonas peligrosas,
exploracion, busqueda visual y abort a zona segura):

- `stop`
- `move_forward`, `move_backward`, `turn_left`, `turn_right`
- `go_to_pose`
- `return_home`
- `patrol_route`
- `guided_demo_route`, `continue_guided_route`
- `take_snapshot`
- `approach_marker`
- `inspect_marker`
- `pick_marker_object`
- `push_object`, `grasp_object`, `press_button`
- `arm_ready`, `arm_stow`, `gripper_open`, `gripper_close`
- `status`

Adaptadores previstos:

- `go_to_pose`, `return_home` y `patrol_route` -> Nav2 `NavigateToPose`
- `move_forward`, `move_backward`, `turn_left`, `turn_right`, `stop` -> `/cmd_vel`, filtrado por `nav2_collision_monitor` a `/cmd_vel_safe`, que es lo unico que escucha la base Go2 visual en simulacion (cadena fail-closed); TurtleBot3 solo se usa con `turtlebot_legacy`
- `approach_marker` -> marcador simulado + Nav2; futuro ArUco + Nav2
- `inspect_marker` -> ArUco + MoveIt/D1
- `pick_marker_object` -> aproximacion Nav2 + agarre D1/MoveIt
- `push_object` -> aproximacion Nav2 + empuje mock suave y acotado
- `grasp_object`, `press_button` -> aproximacion Nav2 + D1 mock; hardware gated
- `take_snapshot` -> camara ROS/bridge host

## Contrato de simulacion visible

La demostracion ROS integrada mantiene una frontera explicita:

- la base Go2 visual se mueve realmente dentro de Gazebo y se verifica por `/odom`; el brazo Z1 es un proxy D1-T visual y simulado, sin conexion hardware;
- los movimientos basicos cierran distancia y giro por odometria, manteniendo un timeout de seguridad para no depender del rendimiento grafico;
- Nav2 planifica y ejecuta los destinos de alto nivel;
- el adaptador cancela un objetivo Nav2 activo antes de ejecutar una orden manual o despachar otro objetivo incompatible;
- RViz muestra mapa, TF, laser, coste, plan y trayectoria;
- `/tfg/sim_demo/scene` publica estaciones y objeto asociado al escenario;
- `/tfg/sim_demo/arm_mock` representa el D1 hasta disponer del actuador integrado;
- `/tfg/sim_demo/front_camera/image_raw` y `/tfg/sim_demo/external_camera/image_raw` representan interfaces de imagen sustituibles por los topics reales.

El launcher de esta simulacion utiliza CycloneDDS con `ROS_DOMAIN_ID=42` y, por defecto, `ROS_LOCALHOST_ONLY=0` para que RViz y los smokes que se abren despues del arranque descubran el grafo. `configure_ros_sim_network.sh --auto` limita la apertura multicast DDS de UFW a la interfaz activa. No es la configuracion del robot: la fase de laboratorio carga el entorno CycloneDDS de Go2 en su interfaz Ethernet.

## Seguridad Nav2 redundante (fail-closed)

La seguridad no vive solo en la capa HRI; tambien a nivel de navegacion:

- Cadena de velocidad fail-closed: Nav2 (velocity_smoother) y el adaptador HRI publican en `/cmd_vel`; un `nav2_collision_monitor` lo filtra hacia `/cmd_vel_safe`, y el robot de Gazebo (`config/gazebo/waffle_tfg.model`) se suscribe SOLO a `/cmd_vel_safe` mediante remapeo ROS explicito `cmd_vel:=cmd_vel_safe`. Consecuencia: sin collision_monitor nadie publica `/cmd_vel_safe` y el robot no se mueve. El monitor tiene un poligono de parada y otro de ralentizacion alimentados por el laser.
- Keepout de costmap: una mascara generada de forma determinista (`tools/generate_keepout_mask.py`) marca como prohibido todo lo exterior al geofence software del SafetySupervisor. Ambos costmaps (local y global) cargan `KeepoutFilter`, de modo que un `NavigateToPose` directo fuera del area segura es rechazado por Nav2 aunque se salte la capa HRI. Las estaciones e inspecciones quedan dentro del geofence con margen mayor que el radio de inflacion, asi que el catalogo de 28 acciones no cambia.
- El launcher arranca monitor + servidores de keepout bajo un lifecycle manager propio y espera a que `/cmd_vel_safe` tenga publicador antes de declarar la demo lista.
- Verificacion: `scripts/smoke_nav2_safety_layers.sh` (icono `V2 25`) comprueba en vivo por fuentes autoritativas (lifecycle get por servicio, log de Gazebo y `action send_goal`), y `tests/test_nav2_safety_config.py` blinda la configuracion offline contra regresiones.

## Interfaz canonica

La UI principal del producto es el Centro de Control (`/control`, puerto 8010, icono de escritorio `V2 00 Centro de Control`): simulador, robot real seguro y panel tecnico, con cola de ordenes server-side, chips de siguientes acciones, confirmacion/descarte por voz y microfono por pulsacion. El panel `/demo` del gateway (puerto 8000) queda como panel HRI avanzado interno (iconos `V2 23`/`V2 24`), no como interfaz principal.

## Criterio de calidad

El stack de voz solo se considera estable cuando:

- responde `GET /api/health`
- registra actividad reciente
- acepta texto y audio
- ejecuta el flujo mock completo
- verifica movimiento real de simulacion por `/odom` y el contrato visible Nav2/camaras/D1 mock
- mantiene la misma semantica tanto en host como en contenedor

## Estado Go2: aceptacion a terminal

El adaptador Go2 de solo lectura publica `tfg.hri.action_state.v1` en `/tfg/hri/action_state`. Un envelope autenticado `tfg.go2.real_command.v1` abre `phase=accepted` con `command_id`, binding del comando y `completion_pending=true`; significa que existe una correlacion, no que la accion haya terminado.

Un terminal `completed`, `failed` o `canceled` solo se proyecta tras validar la autoridad del bridge, la identidad API/stop, el binding exacto y la correlacion pendiente. Para `completed`, el contrato exige evidencia de completion fisico correlacionada. Si falta firma, correlacion o evidencia valida, no se publica un terminal. La UI libera una orden por este estado, no por dispatch, `/hri/execution_result` ni un timeout local. Estos son requisitos de contrato; no acreditan una validacion fisica del Go2.

## Scan-first medido e inventario

En `lab_discovery` y en perfiles hardware, las acciones dependientes del entorno pasan por la decision compartida `perception_bridge.scan_gate`. Para hardware, `POST /api/perception/scan-review` enlaza la revision del operador con evidencia servidor: un ciclo de scan terminal correlacionado, segmentos planificados y completados, yaw observado dentro de tolerancia e inventario publicado despues del terminal. La revision conserva `inventory.updated_at` e `inventory_evidence_id`; no acepta una casilla de UI como prueba suficiente.

El gate exige inventario disponible, fresco y no vacio, cobertura y aceptacion, salud de percepcion, y localizacion 3D validada en hardware. Un cambio material del inventario o su evidencia, un reinicio del gateway o una invalidacion de la salud obliga a re-scan (`must_rescan=true`). `lab_discovery` usa verdad controlada por semilla y los mismos guards; no mide un entorno fisico. El lidar 2D aporta evidencia planar, no localizacion 3D exacta por si solo.

## Interpretacion semantica guardada

`SemanticInterpreter` produce candidatos, nunca acciones. El candidato debe validar `config/hri/semantic_interpreter_candidate.schema.json`, declarar `may_publish_ros=false` y `may_call_task_manager=false`, y pasar por validacion de grafo, `SafetySupervisor` y el parser cerrado antes de una ejecucion. En `/api/dialogue-turn` puede adjuntarse como evidencia no actuante; el adjunto se controla con `VOICE_GATEWAY_SEMANTIC_INTERPRETER_ATTACH_DIALOGUE`.

Las reglas son la ruta determinista. Un backend local loopback puede proponerse primero con `VOICE_GATEWAY_SEMANTIC_INTERPRETER_LOCAL_FIRST_BEFORE_CLOUD`; Gemini es una recuperacion cloud opcional, con timeout, intervalo y fallback `rules_fallback`. La recuperacion de texto desconocido solo reinyecta `reparse_hint.canonical_text` al parser cerrado. Ningun backend semantico puede publicar ROS, llamar a `TaskManager` o evitar `SafetySupervisor`.

## Frontera entre simulacion y primer laboratorio

`SIMULATION` y `lab_discovery` validan contratos HRI, la navegacion y el ciclo scan/inventario con datos controlados. No prueban movimiento Go2, calibracion, cobertura ni completion fisicos. Los perfiles `HARDWARE_SAFE_LAB`, `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y `HARDWARE_FULL_LAB` son rutas de software con gates, no resultados de validacion del robot.

El primer laboratorio requiere supervision presencial, parada de emergencia, perfil y checklist validos, sensores/TF sanos, scan medido aceptado, inventario localizado fresco y adaptador validado antes de habilitar movimiento. Esta documentacion no declara que esas condiciones se hayan validado fisicamente.

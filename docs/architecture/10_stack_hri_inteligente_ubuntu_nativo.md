# Stack HRI inteligente en Ubuntu nativo

Estado: actualizado 2026-07-10. Entorno objetivo: Ubuntu nativo nuevo con RTX 4060, ROS 2
Humble, CycloneDDS, Gazebo, RViz2 y Centro de Control como UI canonica.

## Fuentes oficiales revisadas

- Nav2 Behavior Trees:
  https://docs.nav2.org/behavior_trees/index.html
- `nav2_behavior_tree` Humble:
  https://docs.ros.org/en/humble/p/nav2_behavior_tree/
- Ultralytics YOLO26:
  https://docs.ultralytics.com/models/yolo26
- faster-whisper / CTranslate2:
  https://github.com/SYSTRAN/faster-whisper
- Foxglove ROS 2:
  https://docs.foxglove.dev/docs/getting-started/frameworks/ros2
- OpenAI Structured Outputs:
  https://developers.openai.com/api/docs/guides/structured-outputs
- OpenAI GPT-5.4 nano:
  https://developers.openai.com/api/docs/models/gpt-5.4-nano
- OpenAI API pricing:
  https://developers.openai.com/api/docs/pricing
- Gemini Structured Outputs:
  https://ai.google.dev/gemini-api/docs/structured-output
- Gemini 3.1 Flash-Lite:
  https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite
- Gemini 3.5 Flash:
  https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash
- Gemma 4:
  https://ai.google.dev/gemma/docs/core
- Qwen3:
  https://qwenlm.github.io/blog/qwen3/
- Ollama Structured Outputs:
  https://docs.ollama.com/capabilities/structured-outputs
- llama.cpp grammars / JSON schema:
  https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md
- NVIDIA TensorRT-LLM:
  https://nvidia.github.io/TensorRT-LLM/
- D-FINE:
  https://github.com/Peterande/D-FINE
- Meta Llama 3.2 1B Instruct:
  https://huggingface.co/meta-llama/Llama-3.2-1B-Instruct
- NVIDIA SMI:
  https://docs.nvidia.com/deploy/nvidia-smi/
- ROS 2 Zenoh Humble:
  https://docs.ros.org/en/humble/Installation/RMW-Implementations/Non-DDS-Implementations/Working-with-Zenoh.html
- `zenoh-bridge-ros2dds`:
  https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds
- `rmw_zenoh`:
  https://github.com/ros2/rmw_zenoh
- Piper actual:
  https://github.com/OHF-voice/piper1-gpl

## Diagnostico del repo

El stack actual ya contiene las piezas principales del plan:

- `DialogueManager` mantiene contexto, candidatos, confirmacion y
  `semantic_frame` cerrado.
- `/api/semantic-frame-schema` expone un schema estricto con
  `external_model=disabled`.
- `/api/semantic-interpreter-candidate-schema` expone el contrato futuro para un
  parser IA opcional: candidato JSON, sin ROS ni `TaskManager`.
- `/api/hri-contract-audit` audita acciones, perfiles, affordances y ejemplos.
- `/tfg/hri/action_state` es la verdad runtime que impide anunciar exito antes
  de recibir telemetria.
- `/tfg/perception/detections` publica el inventario `tfg.perception.inventory.v1`.
- `perception_bridge` ya separa deteccion 2D de observacion 3D validada.
- `perception_bridge` expone `motion_target_ready`; solo es `true` cuando la
  observacion esta localizada, supera confianza y viene de una fuente espacial
  declarada como depth/TF o fusion LiDAR.
- `lab_discovery` ya implementa scan-first e instancias ambiguas.

Por tanto, el siguiente paso no es sustituir el grafo por un LLM. El paso
correcto es mejorar comprension y percepcion alrededor del contrato existente.

## Decision de arquitectura

La ejecucion sigue esta autoridad:

```text
usuario
  -> Centro de Control / voz
  -> parser o interprete semantico opcional
  -> semantic_frame validado
  -> DialogueManager / grafo HRI / affordances
  -> SafetySupervisor
  -> TaskManager
  -> ROS 2 / Nav2 / percepcion / robot
  -> action_state como confirmacion
```

Reglas:

- un modelo puede proponer JSON, no publicar ROS;
- el JSON debe validar contra schema cerrado;
- si no valida, se descarta y se pregunta;
- `SafetySupervisor` y `TaskManager` siguen siendo autoridad;
- la voz/UI solo anuncian finalizacion cuando `action_state.phase=completed`;
- en hardware, deteccion 2D informa, pero no habilita navegacion;
- una coordenada no cuenta como objetivo fisico si procede de una fuente visual
  no declarada; el gate de hardware exige `motion_ready_count > 0`;
- movimiento real sigue bloqueado salvo perfil, gates presenciales y
  confirmacion.

## Tecnologias candidatas

### Nav2 Behavior Trees

Nav2 BT se mantiene como motor de navegacion y recuperacion, no como grafo HRI.
La documentacion oficial lo presenta como mecanismo reconfigurable dentro de
Nav2. Encaja para acciones como navegar, pausar cerca de obstaculo o recuperar,
pero no debe asumir conversacion, permisos ni politica de laboratorio.

### Zenoh

Zenoh es candidato serio para la fase de red real con Go2, especialmente si la
camara/LiDAR por Wi-Fi muestra congelamientos por descubrimiento DDS o multicast.
No sustituye ahora a CycloneDDS como baseline canonico de Humble.

Decision local:

- mantener ROS 2 Humble + CycloneDDS como runtime validado;
- estudiar `zenoh-bridge-ros2dds` como puente de laboratorio porque conserva DDS
  dentro de cada host y tuneliza entre maquinas;
- tratar `rmw_zenoh_cpp` como perfil experimental aislado, nunca mezclado con
  sesiones Humble/Jazzy/Kilted ni con smokes canonicos sin rollback;
- medir antes de adoptar: perdida de frames, latencia de `/image`, `/scan`,
  `/tf`, `/cmd_vel`, acciones Nav2, servicios y reconexion;
- no prometer microsegundos ni 90% menos overhead sin evidencia local del
  laboratorio.

El criterio de salida para adoptarlo seria un informe reproducible:

```text
CycloneDDS baseline vs Zenoh bridge
  -> mismo robot/red/rosbag
  -> misma carga de camara + LiDAR + HRI
  -> p50/p95 latencia, jitter, dropped frames, reconexion, CPU/RAM
  -> rollback documentado a CycloneDDS
```

### YOLO26

El camino real de percepcion sigue siendo YOLO26 con pesos locales. La pagina
oficial documenta familia unificada, export ONNX/TensorRT/OpenVINO/CoreML y
ruta NMS-free por defecto. La decision local se mantiene:

- `YOLO26n` como baseline obligatorio;
- `YOLO26s` solo tras benchmark en esta maquina, sensor y dataset;
- runtime sin descargas;
- bundle con hashes y manifiesto antes de perfiles con movimiento;
- 2D solo informa; 3D validado abre candidatos, no ejecuta.

### D-FINE / RT-DETR

D-FINE queda como candidato de investigacion para Fase 4, no como reemplazo
automatico de YOLO26. Antes de tocar el runtime real debe pasar:

- benchmark local en RTX 4060 con la camara real o rosbag equivalente;
- export reproducible ONNX/TensorRT sin descargas en caliente;
- compatibilidad de clases del laboratorio;
- licencia revisada;
- publicacion al contrato `tfg.perception.inventory.v1`;
- comparativa contra YOLO26n/YOLO26s en latencia, precision y estabilidad.

La decision actual es mantener YOLO26 como baseline canonico y aceptar D-FINE
solo si demuestra mejora medible en el dataset del TFG.

### Fusion LiDAR / depth

El inventario diferencia tres niveles:

```text
Detection2D -> informa clase/bbox/color, sin coordenadas ni movimiento
LocalizedObservation -> expone coordenadas metricas
motion_target_ready -> coordenada autorizable: confianza + depth/TF o LiDAR
```

Fuentes admitidas actualmente:

- `depth_camera_info_tf`;
- `yolo26_depth_camera_info_tf`;
- `depth_tf`;
- `lidar_fusion`;
- `pointcloud_fusion`;
- `scan_fusion`;
- `yolo26_lidar_fusion`.

Si una deteccion trae coordenadas desde una fuente no declarada, queda en el
inventario como informacion visual, pero no incrementa `motion_ready_count` y
el scan gate de hardware no desbloquea acciones sobre objetos.

### ASR

`faster-whisper` sigue siendo la mejor opcion local ya integrada. La fuente
oficial indica CTranslate2, menor memoria y cuantizacion int8 CPU/GPU; tambien
advierte compatibilidad CUDA/cuDNN por version de CTranslate2. En RTX 4060 8 GB
tiene sentido benchmarkear `small`, `medium` o distil, pero el backend `mock`
sigue siendo obligatorio para tests y release offline.

TensorRT-LLM con Whisper Turbo queda como candidato de benchmark avanzado. No se
mete como dependencia obligatoria hasta medir instalacion, VRAM, latencia real
con microfono del laboratorio y estabilidad de apagado. El objetivo del TFG es
voz local robusta y testeable; no perseguir una cifra teorica sin evidencia.

### Parser semantico opcional

OpenAI, Ollama y llama.cpp soportan salidas estructuradas/JSON schema con
distintas garantias y limitaciones. Si se anade un modelo, su unico contrato es:

```text
natural_text -> semantic_frame_candidate.json
```

No reemplaza `RuleIntentParser` ni `DialogueManager`; como maximo propone campos
que luego se validan, normalizan y comparan con el grafo. El default permanece
`rules` y no requiere red, claves ni modelos.

La frontera ya aterrizada es
`config/hri/semantic_interpreter_candidate.schema.json`, expuesta por
`/api/semantic-interpreter-candidate-schema`. Ese contrato obliga a:

- `may_publish_ros=false`;
- `may_call_task_manager=false`;
- `must_pass_graph_validation=true`;
- `must_pass_safety_supervisor=true`;
- `reparse_hint.canonical_text` como frase canonica auditable, no como orden
  ROS;
- no incluir campos de ejecucion como `cmd_vel`, `ros_topic` o objetivos Nav2.

El contrato semantico admite tambien destinos cerrados ya conocidos por el
stack (`go_to_known_place`, `return_home`, `go_to_charging_station` y
`emergency_abort_to_safe_zone`). Estos casos no transportan coordenadas libres:
la navegacion normal a zona conocida sigue siendo confirmable/cancelable, y la
contingencia de parada segura conserva su accion explicita. Todo vuelve a pasar
por el `RuleIntentParser`, grafo, confirmacion cuando proceda y
`SafetySupervisor`.

Por tanto, un modelo futuro solo puede proponer una interpretacion de lenguaje
natural. La conversion a `semantic_frame`, las affordances, las confirmaciones y
la ejecucion siguen bajo grafo cerrado, SafetySupervisor y TaskManager.

Desde `semantic_interpreter_candidate` v2, el candidato tambien expone
`reparse_hint`: una frase canonica y un motivo de mapeo (`object_action`,
`speech_aid_recovery`, etc.). Ese hint solo sirve para volver al
`RuleIntentParser`; no autoriza ejecucion y no contiene topicos, servicios ni
objetivos ROS.

Decision de modelos a 2026-07-06:

- local generalista a benchmarkear primero: Qwen3 1.7B y Gemma 4 E2B/E4B,
  porque las fuentes oficiales documentan pesos abiertos/capacidades
  multilingues o function calling mas alineadas con parsing estructurado que la
  referencia antigua de Llama 3.2 1B;
- local ultra-ligero: familia Gemma orientada a function calling o rutas
  equivalentes de pequeno tamano, solo si el corpus cerrado del TFG demuestra
  que basta para `semantic_interpreter_candidate`;
- cloud opcional: GPT-5.4 nano y Gemini 3.1 Flash-Lite son candidatos para
  extraccion estructurada barata/rapida, siempre con clave/red/cuota, timeout y
  fallback a `rules`;
- escalado cloud para frases ambiguas: modelos mini/flash superiores solo si el
  benchmark demuestra que el backend barato o local falla en ambiguedad real;
- Llama 3.2 1B queda como baseline historico posible, no como primera eleccion.

Ningun nombre de modelo se fija como dependencia del runtime. El criterio de
entrada es pasar un corpus local con:

```bash
./scripts/benchmark_semantic_interpreters.sh --backend rules --compact
```

La matriz reproducible ya descarto usar un modelo base por intuicion. Sobre los
626 casos `dev` congelados, Qwen3.5 4B obtuvo 57.83 %, Qwen3 1.7B 39.78 % y
Qwen3 4B 36.58 % de acierto exacto. Ninguno supera la compuerta de release.
Qwen3 1.7B se usa como base QLoRA por su p95 de 1.47 s y 5.52 GB de VRAM libre
tras precarga, no porque ya sea apto para produccion. El proceso completo y sus
hashes se documentan en `14_semantic_model_evaluation_and_release.md`.

El backend `cloud_gemini` ya esta cableado como adaptador opcional de Gemini
Structured Outputs, detras de `TFG_SEMANTIC_BACKEND=cloud` o
`VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND=cloud_gemini`. Por defecto usa
`gemini-3.1-flash-lite` y el endpoint `Interactions API` con un schema compacto;
si falla o entra en cooldown rota a `gemini-3.5-flash` y despues a los dos
modelos 2.5 de reserva. El contrato completo se reconstruye y valida localmente
despues.

La politica de runtime es conservadora:

```text
rules
  -> local_model prearrancado en loopback, si esta configurado
  -> Gemini, solo como recuperacion final si hay clave/cuota/red
  -> rules_fallback
```

`rules` siempre decide primero. Solo se intenta un modelo si el candidato queda
en `unknown`, `needs_clarification`, ambiguedad o baja confianza. Frases claras
no consumen GPU local ni RPM cloud. Ninguna peticion descarga, registra o carga
un modelo. Los lanzadores pueden precargar el backend antes de aceptar ordenes y
despues solo se llama a un endpoint preparado en `127.0.0.1` o `localhost`. No
se aceptan endpoints externos como backend local.

Gemini queda reservado para recuperacion final. Se puede declarar una lista de
modelos con `VOICE_GATEWAY_SEMANTIC_INTERPRETER_GEMINI_MODELS`; si un modelo
tiene timeout, limite de frecuencia o alta demanda, queda en backoff y se intenta
el siguiente. Tambien hay un cooldown preventivo por modelo,
`VOICE_GATEWAY_SEMANTIC_INTERPRETER_CLOUD_MIN_INTERVAL_SECONDS`, para no gastar
cuotas free tier bajas en rafagas de voz incierta. Una compuerta `single-flight`
permite una sola recuperacion cloud simultanea: las peticiones concurrentes
vuelven inmediatamente a reglas y el estado expone `request_in_flight`, sin
consumir otra RPM. Si no hay clave, no hay modelo local disponible, no hay modelo
cloud disponible, el cooldown sigue activo, hay error de red, JSON no valido,
schema incorrecto o una accion critica sin evidencia local, vuelve a
`rules_fallback`.

### TTS

Piper continua como voz local preferente. La rama actual de Piper documenta
motor local y rapido, pero con licencia GPL-3 en el repo OHF. No se debe
vendorizar modelo/codigo sin revisar licencia; mantenerlo como dependencia
externa opcional y conservar texto visible si falla.

### Foxglove

Foxglove Bridge es util para visualizacion web de topics y replay. La
documentacion oficial recomienda `foxglove_bridge` sobre rosbridge para ROS 2.
En este proyecto queda como observabilidad opcional; RViz2/Gazebo y Centro de
Control siguen siendo flujo principal.

## Primera fase aplicada

Cambios de router cerrado aplicados en Ubuntu nativo:

- `ensename/muestrame/visualiza <objeto>` se interpreta como captura read-only.
- `que puedes hacer con eso` usa el objeto activo y muestra affordances, no
  capacidades generales.
- `que ves / que objetos ves / inventario` responde con resumen perceptivo
  read-only; si no hay inventario validado propone foto o barrido 360.
- `semantic_frame` deja de arrastrar objeto previo en turnos genericos.
- El corpus no experto cubre las frases nuevas.

Gates ejecutados:

```bash
python -m pytest tests/test_voice_gateway_api.py::test_dialogue_inventory_question_without_scan_is_read_only \
  tests/test_voice_gateway_api.py::test_dialogue_show_me_object_prepares_read_only_snapshot \
  tests/test_voice_gateway_api.py::test_dialogue_contextual_affordance_question_uses_active_object \
  tests/test_hri_utterance_eval.py -q
./scripts/smoke_hri_semantic_schema.sh
python -m pytest tests/test_hri_dialogue_scenarios.py tests/test_hri_dialogue_playbooks.py \
  tests/test_voice_gateway_api.py tests/test_perceived_object_resolution.py \
  tests/test_voice_gateway_scan_first.py -q
./scripts/smoke_hri_utterance_eval.sh
```

## Segunda fase aplicada

Se creo el contrato `semantic_interpreter_candidate` para el parser inteligente
opcional, sin habilitar ningun modelo ni cambiar el runtime:

- nuevo schema estricto:
  `config/hri/semantic_interpreter_candidate.schema.json`;
- nuevo endpoint:
  `/api/semantic-interpreter-candidate-schema`;
- enlace desde `/api/action-contract` y `/api/runtime-contract`;
- tests para bloquear campos de ejecucion ROS/TaskManager en el candidato.

Esta fase deja preparado el borde `natural_text -> semantic_frame_candidate.json`
sin permitir que un LLM controle el robot ni publique comandos.

## Tercera fase aplicada

Se reforzo el contrato de estado real desde ROS sin cambiar el runtime:

- `/api/runtime/policy` documenta `terminal_phases` y `completion_policy`;
- la fuente de verdad de finalizacion queda declarada como
  `/tfg/hri/action_state`, visible por `/api/runtime/events` y
  `/api/runtime/action-state`;
- la UI `/demo` consume fases busy/terminal desde ese contrato para evitar
  deriva con el backend;
- `/api/runtime-contract` enlaza la politica de finalizacion y declara que la
  voz/UI solo pueden anunciar exito de acciones largas tras
  `action_state.phase=completed`.

Esto convierte la regla "la telemetria confirma" en contrato auditable, no solo
en convencion de implementacion.

## Cuarta fase aplicada

Se aterrizo el interlock espacial de percepcion:

- `PerceivedObject.validated` ya no depende solo de confianza; exige fuente
  espacial fiable;
- cada deteccion publica `motion_target_ready` y `spatial_validation`;
- el resumen del inventario publica `motion_ready_count`;
- `scan_inputs_from_inventory(..., require_localized=True)` usa
  `motion_ready_count` si esta disponible;
- una pose procedente de una fuente visual no declarada queda bloqueada para
  hardware aunque conserve coordenadas para inspeccion.

Esto implementa la regla: la camara describe; depth/TF o LiDAR validan; el gate
decide si puede convertirse en objetivo fisico.

## Quinta fase aplicada

Se anadio una guia operativa contextual al Centro de Control:

- nuevo endpoint `GET /api/control/operational-guide`;
- panel `Siguiente mejor accion` en la UI canonica;
- arranque recomendado de `lab_discovery` desde `IDLE`;
- bloqueo de acciones normales durante `starting`, `stopping` y fases busy de
  `/tfg/hri/action_state`;
- politica orbital-first: inventario inicial inmediato en escenarios simulados
  conocidos; la recuperacion, incluido un giro segmentado si procede, solo se
  ofrece cuando falta cobertura o validacion espacial;
- con inventario listo, sugerencias de voz naturales basadas en clase y color
  del objeto (`la pelota azul`, `la botella verde`);
- los botones no publican ROS: cargan texto, previsualizan o usan el carril de
  prioridad ya existente para estado/parada/interrupcion.

Esta fase convierte parte del conocimiento del stack en producto usable: el
usuario no necesita recordar que decir ni cuando; la UI propone el siguiente
paso compatible con el modo, el runtime y el inventario real disponible.

## Sexta fase aplicada

Se activo la primera fachada real de `SemanticInterpreter`:

- nuevo modulo `voice_gateway.semantic_interpreter`;
- nuevo endpoint `POST /api/semantic-interpret`;
- backend `rules` como baseline determinista y default offline;
- backend `cloud_gemini` opcional, no actuante, con Gemini Structured Outputs y
  fallback a `rules`;
- backend `local_model` operativo mediante Ollama headless en loopback, con
  preparacion, warmup, parada, smoke live y fallback a reglas/Gemini;
- salida validada contra
  `config/hri/semantic_interpreter_candidate.schema.json`;
- el candidato declara siempre `may_publish_ros=false` y
  `may_call_task_manager=false`;
- soporte de intents de aproximacion, inspeccion, foto, barrido, empuje,
  agarre, boton, retorno al origen, zona de carga, zona segura, estado, parada
  y desconocido con aclaracion;
- `/api/dialogue-turn` adjunta `semantic_interpreter` como evidencia validada
  no actuante junto al `semantic_frame` cerrado del grafo;
- `/api/text-command` puede recuperar una orden `unknown` mediante
  `SemanticInterpreter` solo como frase canonica reparseada por
  `RuleIntentParser`; el candidato semantico nunca llega directo a ROS ni a
  `TaskManager`;
- tests de schema, no ejecucion, fallback, dialogo y frases naturales.

Para activar el modo cloud de forma explicita:

```bash
cp .env.example .env
# editar .env local ignorado: activar TFG_SEMANTIC_BACKEND y configurar la
# credencial cloud fuera de Git
./scripts/tfg_control_center.sh
```

Para uso repetible desde el acceso de escritorio, copiar `.env.example` a
`.env`, activar ahi el backend cloud opcional y configurar la credencial solo
en ese fichero local, y arrancar `./scripts/tfg_control_center.sh`. El fichero
`.env` esta ignorado por Git y el lanzador principal lo carga antes de iniciar
Uvicorn.

La clave no se versiona ni se propaga a logs. El backend solo envia texto
reconocido y `tfg.hri.semantic-context.v1`: version del grafo, estado busy,
scan-first y hasta 12 objetos validados con clase/color/affordances. Antes de la
inferencia se selecciona el subconjunto relevante por evidencia del parser. No
se envian imagenes, rosbag, mapas, geometria, poses ni telemetria sensible. La
respuesta del modelo se normaliza localmente: `source`
pasa a `api_model`, `may_publish_ros=false`, `may_call_task_manager=false` y el
`reparse_hint` se regenera en codigo. Si el modelo intenta convertir texto sin
sentido en `stop`, `cancel` o `emergency_abort_to_safe_zone` sin que el parser
local detecte una orden critica, el candidato se rechaza y se usa `rules`.

Esta fase resuelve el hueco principal de usabilidad sin cambiar la autoridad de
seguridad: el sistema ya dispone de una frontera `texto natural -> candidato
semantico validado`, pero ese candidato sigue sin ejecutar nada hasta pasar por
grafo, confirmaciones, `SafetySupervisor`, `TaskManager` y estado ROS real.

## Septima fase aplicada

Se amplio la comprension natural del `SemanticInterpreter` y de `speech_aid`
para reducir friccion en el Centro de Control sin relajar la frontera de
seguridad:

- preguntas espaciales como `que tienes delante` o
  `identifica que objetos tienes delante` se normalizan a barrido/scan y ya no
  se confunden con `move_forward`;
- ordenes imperativas de barrido como `mira toda la sala` y `escanea la
  habitacion` se separan de preguntas de inventario como `que ves`, `mira
  alrededor` o `dime que objetos hay`;
- ordenes naturales adicionales como `haz un escaneo`, `inicia el escaneo` y
  `revisa que hay en la sala` se enrutan a `explore_environment` como accion
  candidata confirmable, no como ejecucion libre;
- preguntas de estado perceptivo como `que objetos tienes localizados` y `dime
  el inventario` quedan como `perception_inventory_report` read-only y no
  generan `command`;
- frases de foto sobre objetos con referencia espacial, por ejemplo
  `fotografia la taza roja de la izquierda`, conservan el objeto/color/referencia
  y generan candidato `take_snapshot`;
- variantes coloquiales de aproximacion como `colocate al lado de la pelota
  azul` generan candidato `approach_object` con frase canonica reparseable;
- ayuda operacional como `como paro el robot` queda como consulta read-only de
  capacidades, mientras `corta la ejecucion` se normaliza a parada y `vuelve a
  un sitio seguro` a retorno seguro;
- las palabras direccionales de una sola palabra (`izquierda`, `derecha`,
  `adelante`, `atras`) ya no roban por fuzzy matching una intencion de objeto
  mas especifica;
- el `SemanticInterpreter` acepta recuperaciones `execute` y `confirm` de
  `speech_aid` como candidatos no actuantes cuando el parser cerrado cae a
  `unknown`; la ejecucion sigue bloqueada hasta pasar por grafo, safety y
  confirmaciones.

Validacion aplicada:

```bash
.venv/bin/python -m pytest -q tests/test_speech_aid.py \
  tests/test_voice_gateway_api.py::test_semantic_interpret_normalizes_natural_lab_object_phrases \
  tests/test_voice_gateway_api.py::test_semantic_interpret_understands_scan_and_contact_without_execution \
  tests/test_voice_gateway_api.py::test_semantic_interpret_inventory_questions_are_read_only_reports \
  tests/test_hri_utterance_eval.py \
  tests/test_voice_gateway_api.py::test_semantic_interpreter_candidate_schema_is_non_executing_boundary
.venv/bin/python tools/benchmark_semantic_interpreters.py --backend rules \
  --output var/tmp/semantic-benchmark-current.json
./scripts/smoke_hri_utterance_eval.sh
.venv/bin/python -m pytest -q
./scripts/smoke_semantic_interpreter_contract.sh
./scripts/validate_hri_offline_release.sh
```

## Unknown intent como aclaracion segura

Las frases que no encajan en el contrato cerrado no se tratan como parada,
aborto ni bloqueo de seguridad. El `DialogueManager` las enruta a
`unknown_intent`:

- no crea `command`;
- no genera accion candidata;
- mantiene `execution_ready=false`;
- devuelve `semantic_frame.intent_type=unknown_intent`;
- usa `execution_contract=dialogue_only`;
- pregunta por una tarea concreta y propone acciones basicas seguras:
  estado, foto, busqueda/escaneo o cancelacion.

Esto conserva el comportamiento fail-closed sin presentar una incomprension
normal de voz como si fuese un fallo de SafetySupervisor. Los bloqueos reales
de objetos peligrosos, perfiles no permitidos o acciones fisicas siguen usando
`blocked_or_unknown` y `formal_state=blocked_by_safety`.

## Watchdog de recursos aplicado

El Centro de Control expone observabilidad local de recursos sin introducir una
accion correctiva automatica:

- endpoint `GET /api/control/resources` con contrato
  `tfg.control_center.resources.v1`;
- lectura de RAM desde `/proc/meminfo`;
- lectura de GPU por NVML si existe o `nvidia-smi` como fallback;
- resumen de VRAM/temperatura en la cabecera del Centro de Control;
- panel tecnico `Recursos GPU/RAM` con detalle JSON plegable;
- politica explicita: `gpu_reset_allowed=false`,
  `shutdown_action=terminate_owned_processes_only` y `cloud_required=false`;
- smoke `./scripts/smoke_gpu_watchdog.sh`.

Esta fase evita usar `nvidia-smi --gpu-reset` como mecanismo normal de parada.
La recuperacion de una GPU bloqueada queda como accion manual posterior a cerrar
procesos propios y revisar consumidores restantes.

## Siguientes fases recomendadas

1. No ampliar listas manuales de frases sin evidencia. Mantener el corpus
   generado por familias del grafo y revisar nuevos fallos como familias, no como
   excepciones sueltas.
2. Completar QLoRA de Qwen3 1.7B con `train`/`dev`, congelar modelo y prompt y
   consumir el holdout de 886 casos una sola vez, con tres repeticiones. No
   activar ningun modelo que no logre 100 % en el contrato versionado y rechazo
   seguro, schema perfecto, cero deriva y p95 menor o igual que 4 s.
3. Benchmark de ASR local con GPU: latencia, RAM/VRAM, cortes half-duplex y
   ruido de laboratorio. Comparar faster-whisper frente a TensorRT-LLM solo con
   evidencia local.
4. Benchmark YOLO26n/YOLO26s y D-FINE con dataset propio y export ONNX/TensorRT;
   no cambiar hardware runtime sin manifiesto aceptado.
5. Conectar panel de evidencia del Centro con latencias ASR/percepcion,
   inventario actual y `action_state`.
6. Evaluar Foxglove solo si mejora grabacion o depuracion sin sustituir RViz2.
7. Usar el watchdog de recursos para avisos de saturacion y cierre ordenado de
   procesos propios, manteniendo cualquier reset de GPU como recuperacion manual.

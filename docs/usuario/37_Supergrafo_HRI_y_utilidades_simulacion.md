# Supergrafo HRI y utilidades de simulacion

Estado: material de explicacion tecnica y revision tecnica.

> **Decision vigente (2026-07-17).** D1 se demuestra exclusivamente en Gazebo:
> no se conecta ni publica hacia hardware Go2. La camara orbital externa es la
> fuente primaria cuando existe y la camara Go2 es auxiliar de diagnostico. Un
> 360 no es default; solo es fallback acotado y justificado por cobertura LiDAR
> o percepcion. `SafetySupervisor` autoriza y `action_state` es la verdad de
> ejecucion y resultado. Las referencias a D1 real posteriores son historicas y
> superadas.

Este documento resume el cambio de perspectiva del TFG:

```text
Antes: robot para ejecutar tareas concretas de seguridad.
Ahora: asistente general de laboratorio para usuarios no expertos.
```

La idea central es que el robot no sea solo una lista de comandos de voz. El
sistema funciona como un asistente guiado: pregunta, propone, bloquea, explica,
recuerda el objeto activo y convierte una conversacion natural en una accion
cerrada, auditable y segura.

No se usa un LLM como controlador del robot. La inteligencia aparente se
consigue con un **supergrafo HRI cerrado**: estados de dialogo, clases de
objetos, affordances, acciones ROS, perfiles sim-to-real y reglas de seguridad.

## Frase corta para presentar

```text
El TFG convierte el Go2-D1 en un asistente de laboratorio controlado por voz:
una persona sin robotica puede pedir tareas de forma natural, el sistema decide
que acciones son posibles para cada objeto y modo, y solo ejecuta ROS si el
contrato, la seguridad y el perfil activo lo permiten.
```

## Arquitectura nueva

```mermaid
flowchart LR
  user["Usuario no experto"] --> cc["Centro de Control Web"]
  cc --> native["Gazebo / RViz2 / rqt nativos"]
  cc --> hri["Voice Gateway HRI"]
  cc --> tech["Panel tecnico: doctors, smokes, logs, rosbag, evidencias"]

  hri --> asr["ASR: whisper / mock / openai"]
  hri --> dm["DialogueManager"]
  dm --> hri_graph["Supergrafo HRI cerrado"]
  hri_graph --> parser["IntentParser + contrato de acciones"]
  parser --> safety["SafetySupervisor"]
  safety --> tm["TaskManager"]
  tm --> runtime{"Runtime"}
  runtime --> sim["SIMULATION: Gazebo, Nav2, Go2 visual, Z1/D1-T simulado, mocks ROS"]
  runtime --> real["HARDWARE: UnitreeRealRuntime con gates"]
```

El Centro de Control es la entrada de usuario. El gateway HRI es la capa de voz,
dialogo y ejecucion controlada. ROS/Gazebo/RViz siguen siendo herramientas
nativas; la web las lanza y supervisa, no las reimplementa.

## Responsabilidades por capa

| Capa | Responsabilidad | No debe hacer |
|---|---|---|
| Centro de Control | Lanzar escenarios, robot real seguro, visualizadores, tests, logs y evidencias | Publicar comandos ROS libres |
| Voice Gateway HRI | Transcribir, previsualizar, dialogar, confirmar y exponer contratos | Saltarse seguridad o inventar acciones |
| DialogueManager | Mantener estado, objeto activo, respuesta hablada y opciones siguientes | Ejecutar ROS directamente |
| IntentParser | Convertir frase a `HighLevelCommand` cerrado | Aceptar acciones fuera del catalogo |
| SafetySupervisor | Validar perfil, limites, confirmacion y bloqueo | Autorizar hardware real por defecto |
| TaskManager | Orquestar accion aceptada, preempcion y resultado | Cambiar de perfil fisico |
| Runtime | Ejecutar en Gazebo/Nav2 o preparar UnitreeRealRuntime | Mezclar rutas de simulacion con robot real |

## APIs principales

### Centro de Control

El Centro corre normalmente en:

```text
http://127.0.0.1:8010/control
```

Endpoints principales:

| Endpoint | Uso |
|---|---|
| `GET /api/control/state` | estado global, modo, procesos, locks de UI |
| `GET /api/control/operational-guide` | siguiente accion segura para la UI segun modo, gateway, inventario y `action_state` |
| `GET /api/control/events` | progreso en directo por SSE |
| `POST /api/control/start-simulation` | arranque transaccional de escenario simulado |
| `POST /api/control/start-real-safe` | entrada a perfil real seguro |
| `POST /api/control/stop` | parada limpia de runtime activo |
| `POST /api/control/emergency-stop` | parada roja prioritaria |
| `POST /api/control/open-tool` | abrir RViz2, Gazebo, rqt o panel voz desde allowlist |
| `GET /api/control/contracts` | snapshot de contratos HRI vivos |
| `POST /api/control/tests/run` | ejecutar doctors y smokes allowlistados |
| `POST /api/control/evidence/export` | paquete de evidencia |

### Gateway HRI

El gateway HRI corre normalmente en:

```text
http://127.0.0.1:8000/demo
```

Endpoints principales:

| Endpoint | Uso |
|---|---|
| `POST /api/preview-command` | texto/audio -> accion candidata sin ejecutar |
| `POST /api/dialogue-turn` | turno proactivo del supergrafo |
| `POST /api/dialogue-execute` | handoff confirmado hacia el runtime |
| `POST /api/text-command` | ejecucion normal tras parser y seguridad |
| `GET /api/action-contract` | catalogo de 23 acciones ejecutables |
| `GET /api/runtime-contract` | frontera sim-to-real activa |
| `GET /api/assistant-graph` | grafo HRI versionado |
| `GET /api/assistant-capabilities` | grupos, objetos y contingencias |
| `GET /api/hri-contract-audit` | auditoria viva de perfiles y affordances |
| `GET /api/dialogue-playbooks` | conversaciones de regresion |
| `POST /api/tts/speak` | respuesta hablada por altavoz local |

## Supergrafo HRI

El supergrafo combina tres grafos:

1. **Grafo conversacional**: estados, preguntas, confirmaciones y recuperacion.
2. **Grafo de objetos**: que acciones tienen sentido para cada clase.
3. **Grafo de ejecucion**: accion HRI -> seguridad -> runtime -> ROS.

```mermaid
stateDiagram-v2
  [*] --> asking_goal
  asking_goal --> understanding_task: voz o texto
  understanding_task --> clarifying_object: falta objeto, zona o color
  understanding_task --> confirming_action: accion candidata
  understanding_task --> blocked_by_safety: fuera del contrato
  clarifying_object --> object_reached: objeto o marcador validado
  clarifying_object --> blocked_by_safety: baja confianza
  object_reached --> suggesting_affordances: opciones por objeto
  suggesting_affordances --> confirming_action: usuario elige accion
  confirming_action --> navigating: navegacion aceptada
  confirming_action --> observing: snapshot o inspeccion sin contacto
  confirming_action --> manipulating_mock: cinematica visible de brazo/objeto mock
  navigating --> task_completed: objetivo alcanzado
  navigating --> recovering: fallo o bloqueo
  observing --> task_completed
  manipulating_mock --> task_completed
  blocked_by_safety --> asking_goal: alternativas seguras
  recovering --> emergency_stopped: parada prioritaria
  emergency_stopped --> asking_goal: reset seguro
```

Cada respuesta de dialogo devuelve:

- `graph_node`: nodo operativo interno;
- `formal_state`: estado HRI defendible;
- `spoken_response`: texto que puede sonar por altavoz;
- `candidate_action`: accion candidata si existe;
- `candidate_command_text`: frase normalizada que se podria ejecutar;
- `requires_confirmation`: si necesita confirmacion;
- `blocked` y `reason`: bloqueo explicito;
- `next_step_options`: opciones que la UI puede mostrar como botones.

## Arbol de utilidades en simulacion

```mermaid
flowchart TB
  sim["SIMULATION"] --> escenarios["Escenarios"]
  sim --> control["Control HRI"]
  sim --> ros["ROS visible"]
  sim --> evidencia["Evidencia"]

  escenarios --> basic["lab_basic: arranque y pruebas simples"]
  escenarios --> semantic["lab_semantic: mapa principal con zonas y objetos"]
  escenarios --> obstacles["lab_obstacles: pasillos, columnas y recuperacion"]
  escenarios --> interaction["lab_interaction: pelota, botella, cono, caja, marcador"]
  escenarios --> discovery["lab_discovery: escaneo 360 y objetos variables"]
  escenarios --> office["lab_office: oficina, mobiliario y objetos HRI"]
  escenarios --> stress["lab_stress: fallos, preempcion y rutas dificiles"]

  control --> voice["Voz o texto"]
  control --> dialogue["Dialogo proactivo"]
  control --> confirm["Confirmar antes de ejecutar"]
  control --> stop["Parada roja siempre disponible"]

  ros --> gazebo["Gazebo: mundo fisico simulado"]
  ros --> rviz["RViz2: TF, mapa, etiquetas, robot, costmaps"]
  ros --> nav2["Nav2: NavigateToPose y rutas"]
  ros --> mocks["Camara, ArUco y D1 mock sustituibles"]

  evidencia --> logs["logs"]
  evidencia --> rosbag["rosbag2"]
  evidencia --> smokes["smokes"]
  evidencia --> contracts["contratos JSON/Markdown"]
```

### Escenarios

| Escenario | Para que sirve | Que se puede mostrar |
|---|---|---|
| `lab_basic` | arrancar rapido y comprobar que el stack funciona | gateway, movimiento simple, RViz/Gazebo |
| `lab_semantic` | escenario principal | zonas, objetos, etiquetas, navegacion y dialogo |
| `lab_obstacles` | probar recuperacion y seguridad | costmaps, rutas bloqueadas, geofence |
| `lab_interaction` | foco en objetos portables | pelota, botella, cono, caja, ArUco |
| `lab_discovery` | sim-to-real de laboratorio abierto | inventario inicial inmediato, recuperacion explicita, objetos variables |
| `lab_office` | demostracion de oficina navegable | mobiliario, estaciones y catalogo estable de objetos HRI |
| `lab_stress` | pruebas severas | preempcion, abortos, saturacion de ordenes |

El selector del Centro de Control obtiene todos los escenarios registrados desde
`commands.scenarios`; esta tabla no debe convertirse en una lista cerrada en la
UI. En la version actual son los siete ids anteriores, incluido `lab_office`.

## Catalogo de acciones

El contrato actual contiene 23 acciones ejecutables. Se agrupan asi:

| Familia | Acciones | Uso |
|---|---|---|
| Sistema | `stop`, `report_status`, `emergency_abort_to_safe_zone` | parar, leer estado, recuperar |
| Movimiento directo | `move_forward`, `move_backward`, `turn_left`, `turn_right` | pasos y giros acotados |
| Navegacion conocida | `go_to_pose`, `return_home`, `go_to_charging_station` | destinos de mapa |
| Rutas | `patrol_route`, `patrol_hazardous_zones`, `explore_environment` | secuencias y exploracion simulada |
| Marcadores y vision | `approach_marker`, `inspect_marker`, `find_visual_target`, `inspect_hazard_zone`, `take_snapshot` | ArUco, color, foto, inspeccion |
| Brazo y pinza mock | `arm_ready`, `arm_stow`, `gripper_open`, `gripper_close`, `pick_marker_object` | D1 mock solo en Gazebo |

La accion `status` existe como alias interno del modelo, pero el contrato
publico usa `report_status`.

Las interacciones `push_object`, `press_button` y `grasp_object` no saltan
directamente al contacto: primero calculan y ejecutan una aproximacion a un
punto de standoff; despues muestran la fase mock de empuje, pulsacion o agarre.
El resultado publico se considera final solo cuando el `action_state` observado
entra en `completed` (o en otra fase terminal explicita), nunca al aceptar o
despachar la orden.

## Objetos y affordances

El punto fuerte del nuevo enfoque es que el usuario puede hablar de objetos,
pero el robot no hace cualquier cosa con ellos.

| Objeto | Ejemplo de voz | Permitido | Bloqueado |
|---|---|---|---|
| Botella | `busca la botella verde` | foto, inspeccion y sujecion D1 simulada | empujar, patear, arrastrar en Go2 |
| Vaso/taza | `inspecciona el vaso rojo` | foto, inspeccion | empujar, transportar, contacto sin D1 |
| Pelota | `ve a la pelota naranja` | foto, aproximacion, empuje suave si area libre | agarre sin herramienta |
| Cubo blando | `busca el cubo blando` | foto, inspeccion, empuje suave candidato | transportar sin D1 |
| Marcador ArUco | `inspecciona el marcador 23` | leer, fotografiar, referencia visual | tocar hasta validar D1 |
| Boton | `pulsa el boton` | foto e inspeccion | pulsar sistemas externos sin permiso/D1 |
| Caja | `inspecciona la caja azul` | foto, inspeccion, aproximacion | empujar, levantar, transportar |
| Cono | `inspecciona el cono naranja` | referencia visual, foto, inspeccion | empujar o agarrar |
| Herramienta | `coge el destornillador` | foto, inspeccion | usar, agarrar o empujar |
| Persona | `saca foto a la persona` | conversacion, estado, foto con permiso | foto sin permiso, seguimiento, contacto |
| Obstaculo | `inspecciona el obstaculo` | foto, marcar zona, evitar | empujar, cruzar, trepar |
| Desconocido | `empuja el objeto raro` | foto, pedir etiqueta | contacto fisico |

Ejemplo defendible:

```text
Usuario: empuja la botella verde
Robot: no puedo empujar una botella porque puede romperse o derramar liquido.
       Puedo hacer una foto, inspeccionarla sin tocar o esperar a que el brazo
       D1 este validado para una sujecion controlada.
```

Otro ejemplo:

```text
Usuario: empuja la pelota naranja
Robot: puedo preparar un empuje suave si la zona esta despejada. Confirmalo
       antes de ejecutarlo.
```

## Destino conocido frente a busqueda visual

Este cambio es importante para explicarlo bien:

| Peticion | Que significa | Ruta tecnica |
|---|---|---|
| `ve al punto 32` | destino conocido por mapa o etiqueta semantica | `go_to_pose` / `approach_marker` |
| `busca el punto amarillo` | tarea perceptiva, no destino fijo | `find_visual_target` mock ahora, detector real futuro |
| `inspecciona el marcador 23` | referencia visual con ID conocido | ArUco mock -> inspeccion |
| `busca la pelota naranja` | objeto de clase conocida con affordances | grafo objeto -> opciones seguras |
| `haz algo con eso` | frase ambigua | pedir aclaracion, no ejecutar |

En simulacion, `lab_discovery` usa una verdad semantica controlada: se generan
al menos siete objetos alrededor del robot por semilla y se publica un
inventario inicial inmediato en el mismo contrato que usara la percepcion real.
El barrido se reserva para recuperar cobertura o validacion perdida. En robot
real, esa ruta debe sustituirse por una combinacion defensiva:

- fiduciales ArUco o etiquetas para zonas fijas, botones y calibracion;
- detector YOLO26 para persona, botella, taza, mochila, silla, pelota, caja,
  boton y cono;
- lidar/depth para distancia, obstaculos y autorizacion de aproximacion;
- `SafetySupervisor` como autoridad final antes de mover o interactuar.

Para el primer detector real conviene priorizar un YOLO pequeno exportable
(`YOLO26n` como base y `YOLO26s` si la latencia del host lo permite). La razon
no es que sea mas "inteligente", sino que encaja con robotica: baja latencia,
salida repetible, despliegue ONNX/TensorRT y clases cerradas. Modelos abiertos
tipo VLM o segmentacion general pueden quedar como apoyo, no como controlador
principal en tiempo real.

## Arbol de movimiento

```mermaid
flowchart TB
  move["Movimiento"] --> direct["Directo acotado"]
  move --> known["Destino conocido"]
  move --> route["Ruta compuesta"]
  move --> visual["Objetivo visual"]
  move --> recovery["Recuperacion"]

  direct --> mf["avanzar / retroceder: distancia max"]
  direct --> turn["girar: grados max"]
  known --> pose["go_to_pose"]
  known --> home["return_home"]
  known --> charging["go_to_charging_station"]
  route --> patrol["patrol_route"]
  route --> hazard["patrol_hazardous_zones"]
  route --> explore["explore_environment"]
  visual --> marker["approach_marker"]
  visual --> color["find_visual_target"]
  recovery --> stop["stop"]
  recovery --> safe["emergency_abort_to_safe_zone"]
```

En `SIMULATION`, estos movimientos se ven en Gazebo y RViz2 mediante el perfil
Go2 visual/Nav2; Z1 es un proxy D1-T exclusivamente simulado. TurtleBot3 queda
como fallback explicito. En robot real, se separan por perfil:

| Perfil | Movimiento |
|---|---|
| `HARDWARE_SAFE_LAB` | bloqueado por defecto; solo estado, camara, rosbag y parada |
| `HARDWARE_MICRO_LAB` | micro-movimientos acotados tras gates presenciales |
| `HARDWARE_MAPPED_LAB` | navegacion real solo con mapa, TF, costmaps y geofence |
| `HARDWARE_ARM_LAB` | entrada historica superada; no habilita D1 en Go2 |
| `HARDWARE_FULL_LAB` | integracion futura completa, nunca modo por defecto |

## Flujo de una orden completa

```mermaid
sequenceDiagram
  participant U as Usuario
  participant C as Centro de Control
  participant G as Gateway HRI
  participant D as DialogueManager
  participant S as SafetySupervisor
  participant T as TaskManager
  participant R as Runtime ROS

  U->>C: Habla o escribe una orden
  C->>G: POST /api/dialogue-turn
  G->>D: procesa texto y objeto activo
  D-->>G: candidato, respuesta hablada, opciones
  G-->>C: preview + seguridad + next_step_options
  C-->>U: muestra texto, intencion y boton ejecutar
  U->>C: confirma
  C->>G: POST /api/dialogue-execute
  G->>S: valida comando
  S->>T: permite o bloquea
  T->>R: ejecuta si procede
  R-->>C: estado, logs, ROS visible en Gazebo/RViz
```

## Que es real y que es mock

| Parte | En simulacion | En robot real |
|---|---|---|
| Locomocion base | real en Gazebo con `/cmd_vel`, `/odom` y Nav2 | preparada por UnitreeRealRuntime, gateada |
| Navegacion | Nav2 real sobre mapa simulado | requiere mapa real, TF, geofence y costmaps |
| RViz2 | real: TF, mapa, robot, etiquetas, costmaps | real si hay topics/TF del Go2 |
| Gazebo | mundo simulado con colisiones | no aplica |
| Camara | mock `sensor_msgs/msg/Image` | topicos Go2/camara si se detectan |
| ArUco/vision | mock o detector opcional | futuro con camara calibrada |
| Brazo D1 | mock `JointState`/marcadores | solo simulacion; sin conexion Go2 |
| Dialogo HRI | real, cerrado, probado | igual que simulacion |
| Parada roja | real en software/gateway | preparada; parada fisica se valida presencialmente |

Los objetos visuales de simulacion se generan como SDF locales desde
`tools/sim_world_generator.py`; el manifiesto registra `visual_source` y que
no se usa mesh externo. No se importan activos externos sin licencia compatible
y procedencia verificable. Esto describe la fuente de la simulacion, no valida
licencias de recursos que no formen parte del catalogo local.

## Seguridad integrada

Reglas que se pueden explicar:

- `stop` y parada roja estan siempre disponibles.
- Toda navegacion, manipulacion o contacto requiere confirmacion.
- Objetos fragiles, afilados, liquidos o desconocidos no se empujan ni agarran.
- Si la percepcion tiene baja confianza, se prefiere foto o etiqueta.
- En `HARDWARE_SAFE_LAB` no hay movimiento fisico.
- En `HARDWARE_MICRO_LAB` solo se permiten pasos cortos con gates.
- En `HARDWARE_MAPPED_LAB` se exige mapa real y geofence.
- Un futuro LLM solo podria emitir candidatos validados por schema, nunca
  publicar ROS ni saltarse `SafetySupervisor`.

## Recorrido recomendado

1. Abrir el Centro de Control.
2. Lanzar `lab_semantic` con Gazebo y RViz2.
3. Verificar que la web no es una demo aislada: abre herramientas ROS nativas.
4. Decir: `que puedes hacer`.
5. Decir: `busca la pelota naranja`.
6. Mostrar que el sistema propone foto, aproximacion o empuje suave.
7. Decir: `empujala`.
8. Mostrar confirmacion y ejecucion si el perfil lo permite.
9. Decir: `busca la botella verde` y despues `empujala`.
10. Mostrar bloqueo razonado y alternativa segura.
11. Decir: `ve al punto 32` y comparar con `busca el punto amarillo`.
12. Pulsar parada roja y mostrar que corta flujo y runtime.
13. Abrir Panel tecnico -> contratos HRI.
14. Mostrar que todo sale de `/api/action-contract`, `/api/runtime-contract` y
    `/api/hri-contract-audit`.

## Mensaje tecnico final

```text
El resultado no es un robot controlado por prompts libres. Es un sistema HRI
cerrado: voz natural por fuera, contrato robotico por dentro. La simulacion
ejecuta movimiento real en Gazebo/Nav2, los mocks estan etiquetados como mocks,
y la misma logica queda preparada para Go2 real por perfiles seguros.
```

## Artefactos que respaldan este documento

- `config/hri/proactive_assistant_graph.json`: estados, objetos, affordances y contingencias.
- `config/hri/dialogue_playbooks.json`: conversaciones esperadas y regresiones.
- `config/hri/semantic_interpreter_candidate.schema.json`: contrato del candidato semantico no ejecutor.
- `ros2_ws/src/apps/voice_gateway/voice_gateway/app.py`: contratos HRI y endpoints.
- `ros2_ws/src/apps/voice_gateway/voice_gateway/semantic_interpreter.py`: fachada `rules` y fallback para interpretacion semantica.
- `ros2_ws/src/apps/voice_gateway/voice_gateway/dialogue_manager.py`: motor de dialogo cerrado.
- `ros2_ws/src/apps/control_center/control_center/app.py`: API del Centro de Control.
- `ros2_ws/src/apps/control_center/control_center/supervisor.py`: supervisor de procesos, modos y herramientas.
- `docs/usuario/19_Catalogo_acciones_HRI.md`: catalogo detallado de acciones.
- `docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md`: explicacion larga del asistente.
- `docs/usuario/36_Centro_Control_TFG.md`: uso operativo del Centro.

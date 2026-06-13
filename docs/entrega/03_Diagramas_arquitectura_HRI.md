# Diagramas de arquitectura HRI

Este documento resume la arquitectura defendible del sistema HRI. Su objetivo
es explicar por que el robot parece inteligente sin delegar el control fisico a
un modelo generativo.

## Principio tecnico

El sistema no usa un LLM como controlador del robot. La arquitectura separa:

- entrada natural del usuario,
- conversion a intencion estructurada,
- dialogo proactivo por grafo cerrado,
- validacion de seguridad,
- ejecucion ROS en simulacion o laboratorio seguro.

El LLM opcional queda limitado a transcripcion o ayuda de lenguaje natural a
frame semantico. La decision de ejecutar se toma por contrato, grafo y
`SafetySupervisor`.

## Flujo principal

```mermaid
flowchart LR
  user["Usuario no experto"] --> input["Voz o texto"]
  input --> gateway["FastAPI voice_gateway"]
  gateway --> asr["ASR local o mock"]
  gateway --> router["Router semantico cerrado"]
  router --> schema["semantic_frame.schema.json"]
  schema --> dialogue["DialogueManager"]
  dialogue --> hri_graph["Grafo HRI y affordances"]
  hri_graph --> confirm["Confirmacion explicita"]
  confirm --> safety["SafetySupervisor"]
  safety --> task["TaskManager"]
  task --> service["ROS service /hri/submit_high_level_command"]
  service --> executable["/hri/high_level_command post-seguridad"]
  service --> result["/hri/execution_result telemetria"]
  executable --> runtime{"Runtime seleccionado"}
  runtime --> sim["SIMULATION: Gazebo, Nav2, RViz2, mocks ROS"]
  runtime --> lab["HARDWARE_SAFE_LAB: Go2 read-only"]
  lab --> blocked["physical_motion_allowed=false"]
  sim --> action_state["/tfg/hri/action_state"]
  action_state --> runtime_api["GET /api/runtime/action-state y SSE"]
  runtime_api --> control_center["Centro de Control"]
  control_center --> user
```

La ruta `SIMULATION` puede ejecutar movimiento real dentro de Gazebo. La ruta
`HARDWARE_SAFE_LAB` mantiene observabilidad, voz, camara y contratos, pero no
habilita movimiento fisico.

El topico `/hri/high_level_command` se trata como orden ejecutable
post-seguridad: el orquestador solo lo publica despues de que
`SafetySupervisor` y `TaskManager` acepten la accion. El topico
`/hri/execution_result` queda para trazabilidad, diagnostico y compatibilidad,
pero el adaptador de simulacion ya no depende de recibirlo para iniciar Nav2.

`/tfg/hri/action_state` es la fuente de verdad de la consola para saber si una
accion esta aceptada, navegando, en espera, completada, fallida, bloqueada,
preemptada, cancelada o en parada extrema. La UI no debe inferir finalizacion
por tiempo ni por una respuesta textual del gateway.

## Estados del asistente

```mermaid
stateDiagram-v2
  [*] --> idle
  idle --> asking_goal: inicio o recomendacion
  asking_goal --> understanding_task: frase recibida
  understanding_task --> clarifying_object: referencia ambigua
  understanding_task --> confirming_action: accion candidata segura
  confirming_action --> executing: confirmacion explicita
  executing --> object_reached: action_state completed
  object_reached --> suggesting_affordances: proponer opciones
  suggesting_affordances --> confirming_action: usuario elige opcion
  understanding_task --> blocked_by_safety: affordance prohibida
  executing --> recovering: action_state failed o blocked
  recovering --> asking_goal: alternativas seguras
  confirming_action --> idle: cancelacion
  blocked_by_safety --> asking_goal: explicar bloqueo
  executing --> emergency_stopped: action_state emergency_stopped
  emergency_stopped --> idle: reset seguro
```

Los estados formales viven en `config/hri/proactive_assistant_graph.json` y se
validan en los smokes HRI. Esto permite explicar el comportamiento como un
supergrafo de dialogo y no como una cadena de comandos sueltos.

## Separacion sim-to-real

```mermaid
flowchart TB
  contract["Contrato HRI comun"] --> sim_mode["Perfil SIMULATION"]
  contract --> lab_mode["Perfil HARDWARE_SAFE_LAB"]
  contract --> micro_mode["Perfil HARDWARE_MICRO_LAB: flag explicito"]
  contract --> mapped_mode["Perfil HARDWARE_MAPPED_LAB: mapa real"]
  contract --> arm_mode["Perfil HARDWARE_ARM_LAB: D1 validado"]

  sim_mode --> nav2_chain["Nav2/adaptador --> /cmd_vel --> collision_monitor --> /cmd_vel_safe --> robot"]
  nav2_chain --> keepout["Filtro keepout de costmap: replica el geofence dentro de Nav2"]
  sim_mode --> sim_perception["Camaras, ArUco y brazo D1 mock"]
  sim_mode --> sim_tests["Smokes de movimiento, catalogo, stress y rosbag2"]

  lab_mode --> go2_read["Go2: DDS, topics, camara, TF si existen"]
  lab_mode --> no_publish["Sin publishers de movimiento"]
  lab_mode --> evidence["Readiness, bags read-only y gates"]
  no_publish --> hard_block["physical_motion_allowed=false"]

  micro_mode --> gates["Supervisor, zona medida, parada fisica y evidencia"]
  mapped_mode --> gates
  arm_mode --> gates
  gates --> adapter["UnitreeRealRuntime con transporte auditado"]
```

La misma orden de voz se interpreta con el mismo router, pero el perfil decide
si puede ejecutarse. Por eso la demo de simulacion es funcional sin convertirla
en una autorizacion implicita para el Go2 fisico.

En la ruta `SIMULATION` el robot recibe la velocidad por la cadena fail-closed
`/cmd_vel` -> `nav2_collision_monitor` -> `/cmd_vel_safe`; solo `/cmd_vel_safe`
llega al robot (remapeo `cmd_vel:=cmd_vel_safe` en
`config/gazebo/waffle_tfg.model`), de modo que sin el monitor el robot no se
mueve. Ademas un filtro keepout de costmap replica el geofence del
`SafetySupervisor` dentro de Nav2: un `NavigateToPose` directo fuera del area
segura es rechazado por Nav2 aunque se salte la capa HRI.

## Inteligencia aparente frente a control cerrado

| Capa | Parece inteligencia porque... | Control real |
|---|---|---|
| Dialogo proactivo | pregunta que quiere hacer el usuario y propone opciones | grafo cerrado de estados |
| Objetos | diferencia botella, pelota, marcador, persona u objeto desconocido | ontologia y affordances versionadas |
| Lenguaje natural | entiende frases no expertas | parser determinista y schema JSON |
| Memoria corta | recuerda el objeto activo y tareas recientes | sesion con TTL, locks y anti-replay |
| Seguridad | rechaza acciones peligrosas y ofrece alternativas | `SafetySupervisor`, perfiles y gates |
| Simulacion | ejecuta movimiento visible en Gazebo/Nav2 | ROS2 Humble, CycloneDDS, dominio 42 |
| Robot real | prepara conexion y observabilidad | modo read-only hasta validacion fisica |

## Frontera de cierre

La parte sin robot real se considera cerrable cuando pasan:

- `scripts/validate_hri_offline_release.sh`,
- smokes HRI de contrato, dialogo, handoff, schema, corpus y TTS,
- smokes de simulacion `voice_nav2` cuando se validan en Ubuntu con GUI/ROS,
- auditoria de paquete de entrega.

La parte fisica queda en otro objetivo: validar con supervisor, zona real,
parada fisica, mapa/geofence y adaptador Unitree antes de permitir cualquier
publisher de movimiento.

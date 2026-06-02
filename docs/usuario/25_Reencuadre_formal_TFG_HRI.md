# Reencuadre formal del TFG hacia asistente HRI de laboratorio

Estado: documento de enfoque vivo, creado el **2026-05-29**.

## Resumen tecnico actualizado

El proyecto se reencuadra como un sistema HRI para que una persona sin conocimientos de robotica pueda interactuar de forma natural, guiada y segura con un robot movil-manipulador basado en Unitree Go2 y brazo D1. La aportacion principal no es ejecutar comandos de voz aislados, sino construir una capa conversacional y de decision que traduzca lenguaje humano a acciones roboticas cerradas, auditables y supervisadas.

El sistema combina:

- una interfaz de voz y texto;
- un motor de dialogo proactivo;
- un grafo cerrado de acciones, objetos y affordances;
- un parser determinista de intenciones;
- un `SafetySupervisor` obligatorio;
- un `TaskManager` desacoplado;
- runtimes separados para `SIMULATION` y laboratorio real.

El runtime activo no usa un modelo real como controlador. La comprension se resuelve con orquestador cerrado, parser, memoria corta y grafo de affordances; cualquier modelo externo futuro, si se evaluase, solo podria proponer una intencion validada por esquema y nunca controlar ROS ni el hardware.

## Antes y ahora

| Aspecto | Enfoque anterior | Enfoque actualizado |
|---|---|---|
| Narrativa | Robot para seguridad, inspeccion y manipulacion peligrosa | Asistente general de laboratorio para usuarios no expertos |
| Valor principal | Ejecutar tareas programadas | Guiar interacciones naturales y seguras humano-robot |
| Voz | Entrada de comandos | Dialogo proactivo, aclaraciones, recomendaciones y feedback |
| Inteligencia | Orquestador cerrado y parser semantico | Grafo cerrado + router determinista auditable |
| Robot real | Objetivo final de ejecucion | Perfil separado, conservador y activado por fases |
| Seguridad | Reglas por comando | Supervisor obligatorio antes de cualquier accion fisica |

## Argumentario para profesores

1. El proyecto no intenta hacer que un modelo gobierne el robot.
2. El proyecto crea una capa HRI para que una persona comun pueda hablar con el robot sin conocer ROS, Nav2, MoveIt ni comandos internos.
3. El robot parece inteligente porque pregunta, recomienda, explica bloqueos y ofrece opciones coherentes segun objeto y perfil.
4. La inteligencia aparente esta limitada por un contrato cerrado: si una accion no esta definida, no se ejecuta.
5. La simulacion permite validar dialogo, navegacion, percepcion mock, brazo mock, seguridad y trazabilidad antes de tocar el Go2 real.
6. El laboratorio real empieza en modo seguro: estado, camara, rosbag, parada y observabilidad; el movimiento real se activa solo cuando exista parada validada, zona fisica y adaptador revisado.

## Que es inteligencia real y que es control cerrado

| Capa | Tipo | Funcion | Puede mover robot |
|---|---|---|---|
| ASR | Percepcion linguistica | Convierte audio a texto | No |
| Router semantico | Interpretacion flexible dentro del contrato | Mapea lenguaje natural a intencion cerrada | No |
| DialogueManager | Control conversacional | Mantiene estado, pregunta, sugiere, bloquea | No |
| Grafo HRI | Contrato cerrado | Define estados, objetos, affordances y salidas | No |
| IntentParser | Determinista | Produce `HighLevelCommand` | No |
| SafetySupervisor | Seguridad | Permite, bloquea o exige confirmacion | No ejecuta; decide |
| TaskManager | Orquestacion | Ejecuta solo si la decision de seguridad lo permite | Si, mediante runtime |
| Runtime | Sim/real | Publica en Gazebo/Nav2 o adaptador Go2/D1 | Si, segun perfil |

## Arquitectura HRI

```mermaid
flowchart TD
  U["Usuario no experto"] --> A["Voz o texto"]
  A --> ASR["ASR local/cloud opcional"]
  ASR --> DM["DialogueManager proactivo"]
  DM --> G["Grafo HRI cerrado"]
  G --> P["IntentParser"]
  P --> S["SafetySupervisor"]
  S -->|bloqueado| B["Respuesta explicativa y alternativa segura"]
  S -->|permitido| T["TaskManager"]
  T --> R{"Perfil activo"}
  R --> SIM["SIMULATION: Gazebo/Nav2/mocks"]
  R --> LAB["HARDWARE_SAFE_LAB: observabilidad sin movimiento"]
  R --> FUT["HARDWARE_MICRO/MAPPED: futuro validado"]
```

## Criterios de exito del nuevo enfoque

- Una persona puede preguntar `que puedes hacer` y recibir opciones utiles.
- `recomiendame una tarea` cambia segun el perfil activo.
- Una orden ambigua genera aclaracion o accion candidata, no ejecucion directa.
- Las acciones de objetos respetan sentido comun: botella no se empuja, pelota puede admitir empuje suave, persona exige consentimiento.
- Toda accion candidata aparece en `/demo` con texto reconocido, intencion, seguridad y resultado.
- En simulacion, las acciones de movimiento se ven en Gazebo/RViz/Nav2.
- En hardware seguro, el mismo dialogo funciona pero no propone ni ejecuta rutas grandes.
- Siempre existe parada extrema y log de actividad.

## Artefactos relacionados

- `docs/usuario/22_Asistente_proactivo_y_grafo_HRI.md`
- `docs/usuario/23_Roadmap_final_asistente_laboratorio.md`
- `docs/usuario/19_Catalogo_acciones_HRI.md`
- `docs/usuario/21_Contratos_mocks_y_robot_real.md`
- `config/hri/proactive_assistant_graph.json`
- `GET /api/project-framing`
- `GET /api/assistant-graph`
- `GET /api/assistant-capabilities`
- `GET /api/lab-day-brief`
- `GET /api/lab-voice-cheatsheet`
- `POST /api/dialogue-turn`

La consola `/demo` muestra el panel **Enfoque del TFG** para que este reencuadre tambien sea visible durante una presentacion, no solo en documentacion Markdown.

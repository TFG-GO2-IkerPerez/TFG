# Asistente proactivo y grafo HRI cerrado

Estado: grafo cerrado ampliado y alineado con runtime ROS el **2026-06-18**.

> **Decision vigente (2026-07-17).** D1 pertenece solo a la simulacion en
> Gazebo y nunca se conecta ni publica hacia Go2. Las referencias posteriores a
> una validacion D1 fisica son historicas y superadas. La camara orbital externa
> es primaria cuando existe; la camara Go2 es auxiliar. El 360 solo es fallback
> acotado por cobertura LiDAR o percepcion. `SafetySupervisor` y `action_state`
> conservan la verdad de autorizacion y resultado.

Roadmap completo asociado: [23_Roadmap_final_asistente_laboratorio.md](23_Roadmap_final_asistente_laboratorio.md).

## Cambio de enfoque

El proyecto deja de presentarse como un robot centrado en tareas de seguridad. El objetivo principal pasa a ser:

```text
Permitir que una persona sin conocimientos de robotica interactue con el Go2-D1 de forma natural, guiada y segura, usando voz y un orquestador cerrado de dialogo sobre un conjunto cerrado de capacidades roboticas.
```

La parte importante no es que el robot espere comandos sueltos, sino que parezca un asistente con iniciativa:

- saluda o pregunta que tarea se quiere realizar;
- propone acciones posibles segun el estado;
- pide aclaraciones si la orden es ambigua;
- adapta las opciones al objeto detectado;
- explica bloqueos de seguridad;
- ofrece alternativas seguras;
- mantiene el humano dentro de un flujo guiado.

La inteligencia aparente debe estar apoyada por un grafo cerrado. No se activa ningun modelo real como controlador; el sistema guia al usuario con estado, memoria corta, affordances y reglas auditables.

## Regla de arquitectura

```text
Usuario
  -> voz/texto
  -> ASR
  -> DialogueManager proactivo
  -> grafo HRI cerrado
  -> parser/contrato de accion
  -> SafetySupervisor
  -> TaskManager
  -> runtime SIMULATION o HARDWARE
```

El DialogueManager se usa como **planificador conversacional y selector de intenciones**, no como controlador directo de robot.

Permitido al orquestador:

- interpretar lenguaje natural;
- elegir una accion existente del grafo;
- preguntar: "quieres que haga una foto, lo sujete o lo inspeccione?";
- explicar: "no puedo empujar una botella porque podria romperse";
- recomendar tareas disponibles;
- convertir conversacion en un payload HRI.

Prohibido al orquestador:

- publicar ROS directamente;
- inventar una accion no documentada;
- saltarse confirmaciones;
- desbloquear hardware real;
- convertir una percepcion no validada en destino fisico;
- mover brazo o base real sin pasar por `SafetySupervisor`.

## Artefacto versionado

El grafo inicial esta en:

```text
config/hri/proactive_assistant_graph.json
```

Se consulta por HTTP en:

```bash
curl http://127.0.0.1:8000/api/assistant-graph
```

El cruce operativo entre grupos de capacidades, acciones ROS, perfiles y affordances se consulta en:

```bash
curl http://127.0.0.1:8000/api/assistant-capabilities
```

Ese endpoint es el indice de producto para explicar que puede hacer el asistente ahora, que queda bloqueado en hardware seguro y que sigue como mock sustituible.

Para obtener sugerencias segun contexto y objeto:

```bash
curl -X POST http://127.0.0.1:8000/api/assistant-suggestions \
  -H "Content-Type: application/json" \
  -d '{"context":"object_detected","object_class":"bottle"}'
```

Para procesar una frase completa contra el motor proactivo:

```bash
curl -X POST http://127.0.0.1:8000/api/dialogue-turn \
  -H "Content-Type: application/json" \
  -d '{"text":"robot, empuja la botella verde","session_id":"demo"}'
```

La respuesta no ejecuta ROS. Devuelve el estado de dialogo, la respuesta que puede decir el robot, la accion candidata si existe y la decision de seguridad.

Cuando el humano revisa el candidato y pulsa ejecutar, la consola usa:

```bash
curl -X POST http://127.0.0.1:8000/api/dialogue-execute \
  -H "Content-Type: application/json" \
  -d '{
    "session_id":"demo",
    "expected_command_text":"robot, avanza 20 centimetros",
    "explicit_confirm":true
  }'
```

Ese endpoint no publica ROS directamente. Reutiliza el mismo flujo de `/api/text-command`, por lo que conserva parser, `SafetySupervisor`, `TaskManager`, proxy ROS, metricas y logs. Ademas consume el candidato despues de ejecutarlo para impedir replay accidental desde la interfaz.

Ejemplo:

```text
Usuario: empuja la pelota naranja
DialogueManager: candidato seguro = `push_object(ball_orange, 0.20 m)`
Humano: revisa y pulsa ejecutar
Gateway: POST /api/dialogue-execute
Runtime: Nav2 alcanza la pose de observacion y ejecuta el empuje mock acotado,
o lo bloquea fuera del perfil permitido
```

En el Centro de Control, esa respuesta se muestra como respuesta del robot y puede reproducirse por altavoz local mediante Piper offline. Si Piper no esta disponible, la respuesta queda como texto visible. Esta ruta no toca la CPU ni el altavoz del Go2.

Frases conversacionales ya cerradas:

- `hola robot, quien eres`;
- `que puedes hacer`;
- `recomiendame una tarea`;
- `cancela`;
- `confirmo`.

La recomendacion es dependiente del perfil activo. En `SIMULATION` puede sugerir navegacion en Gazebo/Nav2; en `HARDWARE_SAFE_LAB` solo recomienda estado, camara, snapshot, rosbag y parada, dejando los micro-movimientos como intenciones reconocidas pero bloqueadas.

Ejemplo esperado:

```text
Objeto: botella
Permitido: foto, inspeccion y sujecion simulada en Gazebo
Bloqueado: empujar, patear, arrastrar
Motivo: puede romperse o derramar liquido
```

## Estados principales del grafo

| Estado | Funcion |
|---|---|
| `idle` | el robot pregunta que se quiere hacer y ofrece capacidades |
| `goal_selection` | el usuario expresa una tarea libre |
| `known_place_selected` | destino conocido por mapa o configuracion |
| `object_requested` | se necesita localizar o validar un objeto |
| `object_detected` | el robot ofrece acciones compatibles con el objeto |
| `object_affordance_menu` | menu de acciones segun tipo de objeto |
| `area_requested` | inspeccion o visita a una zona |
| `navigation_confirm` | confirmacion antes de movimiento |
| `navigating` | ejecucion de ruta con stop siempre disponible |
| `manipulation_confirm` | confirmacion antes de contacto/brazo |
| `blocked_or_unknown` | explicacion de bloqueo y alternativas |
| `task_complete` | cierre de tarea y pregunta siguiente |
| `free_conversation` | conversacion sin ejecutar robot fuera del grafo |
| `asking_goal` | estado formal equivalente a espera proactiva inicial |
| `understanding_task` | interpretacion de tarea antes de parser/seguridad |
| `clarifying_object` | pregunta por objeto, color, marcador o zona |
| `confirming_action` | confirmacion humana de accion candidata |
| `observing` | observacion/captura sin contacto fisico |
| `object_reached` | llegada a objeto o referencia visual |
| `suggesting_affordances` | menu de acciones permitidas por objeto |
| `manipulating_mock` | manipulacion visible solo en Gazebo |
| `blocked_by_safety` | bloqueo explicito por SafetySupervisor/affordance |
| `task_completed` | cierre formal de tarea |
| `recovering` | recuperacion ante ruta bloqueada o fallo |
| `emergency_stopped` | parada de emergencia activa o enviada |

## Objetos y sentido comun

El robot no debe reaccionar igual ante todos los objetos.

| Objeto | Acciones razonables | Acciones bloqueadas | Motivo |
|---|---|---|---|
| Botella | fotografiar, inspeccionar, sujetar con D1 mock en simulacion | empujar, patear, arrastrar en Go2 | puede romperse o derramar |
| Pelota | fotografiar, acercarse, empujar mock suave si area despejada | agarrar si no hay herramienta validada | se puede desplazar sin romperse |
| Etiqueta/ArUco | leer ID, fotografiar, usar como referencia | tocar hasta validar D1 | primero es referencia visual |
| Boton conocido de demo | fotografiar, inspeccionar, pulsar una vez con D1 mock en Gazebo | pulsar sistemas desconocidos o en Go2 | puede activar sistemas externos |
| Caja | fotografiar, inspeccionar, aproximar si zona validada | empujar, patear, transportar sin D1 validado | puede pesar, romperse o comprometer estabilidad |
| Persona | saludar, explicar estado, pedir permiso | foto, seguimiento, aproximacion o contacto sin consentimiento | interaccion humana requiere consentimiento y distancia |
| Obstaculo | fotografiar, inspeccionar, marcar zona bloqueada, evitar si Nav2 esta validado | empujar, patear, agarrar, trepar | primero se evita o se replanifica |
| Desconocido | foto, pedir marcador, inspeccion sin contacto | empujar, agarrar, patear, pulsar | riesgo desconocido |

Esta capa convierte "vida" en comportamiento controlado:

```text
Usuario: ve a la botella verde.
Robot: localizo la botella. Cuando llegue puedo fotografiarla, inspeccionarla sin tocar o sujetarla si el brazo esta validado. No la empujare porque podria caer o romperse.
```

```text
Usuario: ve a la pelota naranja.
Robot: puedo acercarme, hacer una foto o empujarla suavemente si la zona esta despejada. Quieres que lo haga?
```

```text
Usuario: toca la etiqueta 32.
Robot: puedo leer el marcador 32 y sacar una foto. Tocar fisicamente queda bloqueado hasta validar el brazo D1.
```

## Relacion con simulacion

En `SIMULATION`, el grafo puede demostrar muchos flujos:

- buscar objeto mock;
- navegar a destino conocido;
- llegar a una zona;
- preguntar accion posterior;
- ejecutar foto mock;
- ejecutar brazo D1 mock;
- bloquear acciones incoherentes;
- mostrar explicacion en la web.

Las acciones `push_object`, `grasp_object` y `press_button` no son alias de
movimientos genericos. Conservan objeto, clase, limite y confirmacion. Si se
lanzan directamente, el adaptador primero navega a una pose de aproximacion
segura y solo despues completa la interaccion mock. Si se eligen durante un
recorrido guiado, la base ya esta situada y la accion se ejecuta sin abandonar
el contexto del recorrido.

Lo que se mueva en Gazebo/Nav2 sigue siendo real dentro de la simulacion. Lo que sea vision, objeto o brazo se etiqueta como mock sustituible.

## Relacion con robot real

En `HARDWARE_SAFE_LAB`, el grafo debe comportarse como asistente, pero con menos permisos:

- puede conversar;
- puede explicar capacidades;
- puede consultar estado;
- puede mostrar camara;
- puede sacar snapshot si existe el bridge;
- puede reconocer "avanza 20 cm" como intencion futura;
- debe bloquear movimiento, navegacion y cualquier accion D1 en Go2.

El valor para revision tecnica es claro: el mismo sistema entiende tareas generales, pero adapta lo ejecutable al perfil real.

## Recorridos guiados interactivos

El grafo define dos recorridos sobre `lab_semantic`:

1. `guided_objects`: botella, pelota, caja y boton.
2. `guided_capabilities`: ArUco 23, objetivo amarillo, carga y zona segura.

En cada objetivo el runtime entra en `awaiting_choice`. El robot describe el
contexto y ofrece solo las affordances validas para ese objetivo. El usuario
puede ejecutar una accion, consultar estado, detener o decir `siguiente
objetivo`. No existe avance automatico ni cierre conversacional prematuro.

### 1. Encendido conversacional

```text
Robot: Sistema preparado. Puedo iniciar una ruta guiada, buscar un objeto,
navegar a una zona o explicar las capacidades disponibles. Que te apetece
hacer?
```

### 2. Tarea con objeto fragil

```text
Usuario: ve a la botella verde.
Robot: Me acercare a una pose segura junto a la botella. Al llegar podras
elegir foto, inspeccion o agarre mock. No la empujare porque podria caer o
derramarse.
```

### 3. Tarea con objeto empujable

```text
Usuario: empuja la pelota naranja.
Robot: La pelota admite un empuje suave y acotado. Primero alcanzare la pose
de observacion y mantendre la parada disponible durante toda la accion.
```

### 4. Tarea con etiqueta

```text
Usuario: toca la etiqueta 32.
Robot: Puedo leer el marcador y sacar foto. El contacto fisico queda bloqueado hasta validar el brazo D1.
```

### 5. Bloqueo inteligente

```text
Usuario: empuja la botella.
Robot: No voy a empujar una botella. Puede romperse o derramar liquido. Puedo fotografiarla, inspeccionarla o sujetarla cuando el brazo este validado.
```

## Implicaciones para desarrollo

Prioridad tecnica nueva:

1. hacer que `/demo` muestre el estado conversacional del grafo;
2. dar salida hablada local a la respuesta proactiva;
3. mantener confirmacion/cancelacion multi-turno antes de ejecutar cualquier candidata;
4. ampliar el router semantico determinista como selector de nodos del grafo;
5. ampliar parser para nuevos objetos generales cuando aparezcan en laboratorio;
6. mantener los objetos Gazebo/RViz alineados con el catalogo semantico;
7. ampliar affordances solo con regla, adapter y test;
8. ejecutar los playbooks y `smoke_hri_guided_routes.sh` como gates;
9. sustituir mocks de percepcion solo tras validacion presencial; D1 permanece
   solo en Gazebo.

## Contrato del orquestador cerrado

La configuracion del orquestador debe incluir:

- lista cerrada de acciones;
- lista cerrada de objetos y affordances;
- perfil actual (`SIMULATION`, `HARDWARE_SAFE_LAB`, etc.);
- estado de seguridad;
- estado de percepcion;
- ultima accion;
- instrucciones de salida JSON.

Salida esperada:

```json
{
  "graph_node": "object_affordance_menu",
  "spoken_response": "He encontrado la pelota. Puedo fotografiarla, acercarme o empujarla suavemente si confirmas.",
  "candidate_action": "push_if_clear",
  "requires_confirmation": true,
  "blocked": false,
  "reason": null
}
```

Si el usuario pide algo fuera del contrato:

```json
{
  "graph_node": "blocked_or_unknown",
  "spoken_response": "No puedo hacer eso de forma segura. Puedo sacar una foto, inspeccionar o pedirte que marques el objeto.",
  "candidate_action": null,
  "requires_confirmation": false,
  "blocked": true,
  "reason": "accion fuera del grafo HRI cerrado"
}
```

## Criterio de exito

El robot debe parecer inteligente porque:

- entiende intenciones generales;
- toma iniciativa conversacional;
- ofrece opciones coherentes;
- diferencia objetos;
- explica por que algo no se puede hacer;
- mantiene continuidad de tarea;
- reacciona a contratiempos.

Pero tecnicamente sigue siendo seguro porque:

- todo acaba en acciones cerradas;
- toda accion pasa por `SafetySupervisor`;
- todo modo real empieza capado;
- los mocks estan etiquetados;
- ningun modelo real controla ROS directamente.

Los estados formales anteriores conviven con nombres operativos ya usados por la implementacion. El campo `state_aliases` del grafo documenta esa correspondencia para no romper la demo estable mientras se amplian los flujos.

El campo `formal_state_model` fija el contrato que debe respetar cualquier ampliacion: estado inicial `asking_goal`, terminales `task_completed` y `emergency_stopped`, estados de seguridad `blocked_by_safety/recovering/emergency_stopped`, y transiciones que siempre deben resolver a nodos existentes. Esto permite mostrar a los revision tecnica un flujo de dialogo vivo sin abrir la puerta a acciones inventadas.

Tambien se tratan como conversacion segura las preguntas de capacidades (`que puedes hacer`, `explica tus capacidades`) y las recomendaciones sobre un objeto concreto (`que hago con la botella`). En ese caso el asistente no devuelve una recomendacion generica: abre el menu de affordances del objeto y conserva sus bloqueos de seguridad.

Cada respuesta de `/api/dialogue-turn` expone ahora dos niveles: `graph_node` para compatibilidad operativa y `formal_state` para el estado HRI defendible en memoria, logs e interfaz. Por ejemplo, `object_affordance_menu` se presenta como `suggesting_affordances`.

La memoria corta de sesion conserva `target_object` y `target_descriptor`. Asi, si el usuario dice primero `busca la botella verde` y luego `empujala`, el segundo turno hereda la botella verde y mantiene el bloqueo de empuje por fragilidad. Si el contexto era `pelota naranja`, la misma frase genera una candidata de empuje suave y confirmable.

La misma ontologia incluye zonas semanticas (`safe_zone`, `charging_station`, `inspection_zone`). Son entidades del grafo con affordances propias: se puede navegar a ellas en simulacion o usarlas como referencias de recuperacion, pero no se tratan como objetos manipulables.

Para laboratorio real, la ontologia debe entenderse como un kit portable de objetos traidos por el proyecto, no como un laboratorio con equipamiento especial. Las clases actuales cubren objetos cotidianos:

- `bottle` y `cup`: fragiles o con riesgo de derrame; inspeccion/foto si, empuje no.
- `ball` y `soft_object`: objetos de baja energia para futuro empuje suave acotado.
- `cone`: referencia visual portable para delimitar zona o punto de llegada, no objeto de empuje.
- `box`: volumen de peso desconocido; transporte bloqueado hasta D1 validado.
- `tray`: clase conservadora disponible si aparece, pero no recomendada como primer objeto fisico por su carga inestable.
- `tool`: objeto duro o cortante; uso/agarrado bloqueado.
- `marker`: referencia visual ArUco, no objeto de contacto.
- `person`: conversacion/permiso; contacto, foto o seguimiento quedan bloqueados sin consentimiento.

La bateria `scripts/smoke_hri_dialogue_scenarios.sh` valida flujos completos de usuario no experto: capacidades, botella con bloqueo contextual, pelota con empuje limitado, marcador/persona conservadores, zonas semanticas, objeto desconocido y perfil `HARDWARE_SAFE_LAB`.

## Contratiempos cerrados

El asistente no solo reacciona a ordenes ideales. El grafo declara contratiempos esperables para que el robot parezca proactivo sin improvisar:

| Contratiempo | Respuesta segura |
|---|---|
| `marker_not_visible` | no usa el marcador como objetivo fisico; pide recolocar, hace foto o vuelve a tarea segura |
| `zone_occupied` | bloquea movimiento/contacto y propone snapshot, estado o alternativa |
| `object_unreachable` | no fuerza alcance; pide etiqueta cercana o evidencia visual |
| `object_fallen` | trata la caida como bloqueo; registra evidencia y no fuerza empuje/agarre |
| `spill_risk` | trata liquido/derrame como zona no cruzable; bloquea navegacion y contacto |
| `low_perception_confidence` | exige foto, etiqueta o confirmacion humana antes de moverse/tocar |
| `emergency_or_user_discomfort` | prioridad humana: parada logica, limpieza de tarea candidata y no reanudar sin nueva orden |

Estos contratiempos se exponen en `/api/assistant-capabilities` y se validan con `scripts/smoke_hri_dialogue_scenarios.sh`. No ejecutan ROS directamente; solo actualizan estado, explican el bloqueo y devuelven alternativas dentro del contrato.

### Bloqueo persistente tras emergencia

Cuando el turno cae en `emergency_stopped`, la sesion activa queda marcada con `safety_lock`. Ese bloqueo no es un simple mensaje: mientras siga activo, el asistente rechaza nuevas ordenes fisicas aunque sean validas en otro contexto. Solo permite:

- `robot, estado` para obtener diagnostico de solo lectura;
- `robot para` para mantener parada;
- `cancela` o `reinicia conversacion` para limpiar la sesion y volver a empezar desde estado seguro.

Ejemplo:

```text
Usuario: demasiado cerca.
Robot: Prioridad de seguridad humana. Envio parada logica...
Usuario: avanza 20 centimetros.
Robot: No acepto nuevas acciones fisicas porque la parada de seguridad sigue activa.
Usuario: reinicia conversacion.
Robot: vuelve a preguntar que tarea se quiere realizar.
```

El campo `safety_lock` aparece en `/api/dialogue-turn` y `/api/dialogue-state`, por lo que la interfaz puede mostrar de forma explicita que el sistema no esta listo para reanudar movimiento.

## Memoria corta y siguientes pasos

Cada turno mantiene memoria corta de sesion:

- objeto y descriptor activo (`target_object`, `target_descriptor`);
- ultima accion candidata;
- ultimo resultado logico (`last_outcome`, `last_reason`);
- bloqueo persistente si existe (`safety_lock`).
- tarea activa (`active_task`) con estado, objeto, accion candidata, motivo y turno;
- historial reciente (`recent_tasks`) para auditar bloqueos, cancelaciones y confirmaciones.
- frame semantico (`semantic_frame`) con intencion, objetivo, accion solicitada,
  riesgo y contrato de ejecucion del turno.

Ademas, `/api/dialogue-turn` y `/api/dialogue-state` devuelven `next_step_options`. Este campo es una lista estructurada de opciones permitidas para el siguiente turno, no solo texto libre. Cada opcion incluye:

- `id`: accion del grafo o recuperacion;
- `label`: texto legible para la interfaz;
- `kind`: `read_only`, `safety`, `confirmation`, `recovery` o `suggestion`;
- `command_text`: frase que puede cargarse en la consola si existe;
- `enabled`: si la opcion esta operativa ahora;
- `reason`: motivo cuando queda pendiente o bloqueada.

Ejemplo despues de una emergencia:

```json
[
  {"id": "report_status", "kind": "read_only", "command_text": "robot, estado", "enabled": true},
  {"id": "stop", "kind": "safety", "command_text": "robot para", "enabled": true},
  {"id": "dialogue_reset", "kind": "recovery", "command_text": "reinicia conversacion", "enabled": true},
  {"id": "cancel", "kind": "recovery", "command_text": "cancela", "enabled": true}
]
```

Esto permite que la UI guie a una persona no experta sin inventar botones ni depender de un LLM.

El usuario tambien puede pedirlo en lenguaje natural con frases como `que alternativas seguras tengo`, `que opciones tengo` o `que puedo hacer ahora`. El gestor responde usando el contexto activo: si habia una botella, ofrece acciones seguras para botella; si habia una emergencia, solo ofrece estado, parada, cancelacion o reinicio.

La memoria de tarea no ejecuta el robot. Sirve para que la capa HRI pueda encadenar dialogos de forma defendible:

```text
busca la botella verde -> active_task objeto=bottle
empujala -> misma tarea, status=blocked, motivo=botella fragil
que alternativas seguras tengo -> misma tarea, opciones=foto/inspeccion/estado
cancela -> tarea cerrada como cancelled y vuelta a idle
```

Para personas se aplica una regla especifica: `saca foto a la persona` queda
bloqueado por defecto; si en el siguiente turno se registra consentimiento
explicito (`la persona ha dado permiso`, `con permiso`, etc.), el grafo solo
habilita `take_snapshot` de lectura. No habilita seguimiento, aproximacion ni
contacto.

Las referencias ambiguas tampoco se convierten en accion fisica. Frases como
`haz algo con eso`, `cogelo`, `mueve eso` o `ve alli` pasan a
`clarifying_object`: el asistente pide objeto, color, marcador o zona y ofrece
foto/etiqueta como siguiente paso seguro. Esto evita que un usuario no experto
arrastre al robot hacia objetivos no validados.

El `semantic_frame` es la pieza que permite explicar que el robot no esta siendo
controlado por un LLM libre. Cada frase queda reducida a un frame auditable:

```json
{
  "router": "closed_graph_orchestrator",
  "external_model": "disabled",
  "intent_type": "object_interaction",
  "object_class": "bottle",
  "requested_action": "push",
  "motion_required": true,
  "contact_required": true,
  "execution_contract": "blocked_by_graph_or_safety"
}
```

## Playbooks ejecutables

El archivo `config/hri/dialogue_playbooks.json` recoge conversaciones completas que deben seguir funcionando:

- capacidades iniciales;
- botella fragil con bloqueo contextual;
- pelota con empuje suave candidato;
- marcador ArUco como referencia visual segura y contacto bloqueado;
- boton que se puede inspeccionar pero no pulsar sin permiso;
- caja que se puede inspeccionar pero no recoger sin D1 validado;
- obstaculo como inspeccion de solo lectura;
- zona de inspeccion como destino semantico confirmable;
- objeto desconocido con contacto bloqueado;
- zonas semanticas que exigen confirmacion antes de navegar;
- cancelacion de una candidata pendiente;
- parada logica siempre disponible;
- marcador no visible;
- ruta ocupada por persona;
- foto a persona bloqueada por consentimiento;
- bloqueo persistente tras emergencia hasta reset o cancelacion;
- perfil `HARDWARE_SAFE_LAB` con movimiento reconocido pero bloqueado.

Estos playbooks se ejecutan con `scripts/smoke_hri_dialogue_playbooks.sh`. Sirven como contrato de producto para ampliar el asistente sin depender de un modelo real ni de prompts no verificables.

Tambien estan disponibles desde el gateway:

```bash
curl http://127.0.0.1:8000/api/dialogue-playbooks
```

Ese endpoint permite que la interfaz, una revision tecnica o una herramienta de auditoria listen las conversaciones soportadas y sus expectativas sin acoplarse a rutas internas del repositorio.

La consola `/demo` consume ese endpoint en el bloque **Conversaciones probadas**. Cada playbook muestra perfil, numero de turnos y primera frase, con un boton para cargarla en el flujo normal de previsualizacion.

## Contrato versionado del router semantico

El router cerrado publica un `semantic_frame` por turno. Su forma no queda
implicita en el codigo: se valida con
`config/hri/semantic_frame.schema.json` y se expone en
`GET /api/semantic-frame-schema`.

El schema bloquea propiedades adicionales, fija
`router=closed_graph_orchestrator` y `external_model=disabled`, y enumera los
contratos de ejecucion posibles. Describir una intencion nunca autoriza ROS:
el handoff fisico sigue pasando por `/api/dialogue-execute`,
`SafetySupervisor` y el runtime inyectado.

Validacion:

```bash
./scripts/smoke_hri_semantic_schema.sh
```

## Matriz de cobertura cerrada

`GET /api/hri-contract-audit` no es solo un listado informativo. Calcula un
estado `ready` a partir de condiciones verificables:

- cada accion ejecutable tiene perfiles `simulation`, `lab_safe` y `lab_micro`;
- cada accion tiene al menos un ejemplo de voz parseable;
- no hay referencias colgantes en los grupos HRI;
- cada clase de objeto tiene un playbook ejecutable;
- cada contingencia tiene un playbook ejecutable.

La evidencia rapida se genera con:

```bash
./scripts/smoke_hri_coverage_matrix.sh
```

## Ciclo de vida de sesion

La memoria corta no es ilimitada. `DialogueManager` aplica:

- TTL de inactividad de 15 minutos;
- maximo de 64 sesiones activas;
- expiracion de candidatos pendientes junto con su sesion;
- expulsion LRU solo para sesiones sin lock;
- conservacion indefinida de locks de seguridad hasta reset explicito.

La telemetria agregada, sin texto ni identificadores de conversacion, queda en
`GET /api/dialogue-session-health`.

Validacion:

```bash
./scripts/smoke_hri_session_lifecycle.sh
```

## Evaluacion de frases no expertas

Los playbooks validan flujos canonicos. El corpus
`config/hri/non_expert_utterance_corpus.json` valida parafrasis coloquiales y
genera metricas repetibles sin API externa:

```bash
./scripts/smoke_hri_utterance_eval.sh
```

La guia de interpretacion esta en
`docs/usuario/27_Evaluacion_lenguaje_no_experto.md`.

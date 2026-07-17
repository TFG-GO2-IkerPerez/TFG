# Interfaces publicas

> **Decision vigente (2026-07-17).** D1 es exclusivamente una capacidad de
> simulacion: no se conecta ni publica hacia hardware Go2 y sus acciones se
> demuestran solo en Gazebo. Cuando existe, la camara orbital externa es la
> fuente primaria; la camara del Go2 es auxiliar de diagnostico. Un giro de 360
> grados no es el flujo por defecto: solo puede solicitarse como recuperacion
> acotada y explicita si la cobertura LiDAR o la percepcion lo exige. La verdad
> de ejecucion y finalizacion sigue siendo `SafetySupervisor` junto con
> `/tfg/hri/action_state`.

## Contrato HRI minimo

### Servicio

- `/hri/submit_high_level_command`
- tipo: `go2_d1_interfaces/srv/SubmitHighLevelCommand`

### Mensajes

- `go2_d1_interfaces/msg/HighLevelCommand`
- `go2_d1_interfaces/msg/ExecutionResult`

## Semantica

### Entrada de alto nivel

Debe transportar:

- texto original y normalizado
- accion
- objetivo
- parametros serializados
- fuente
- confianza
- necesidad de confirmacion
- `auto_confirm` como compatibilidad historica
- `confirmation_count` para contar confirmaciones humanas explicitas

### Resultado de ejecucion

Debe transportar:

- aceptado o rechazado
- ejecutado o no
- confirmacion requerida o no
- confirmaciones requeridas y confirmaciones aportadas
- estado antes y despues
- motivo o razon de bloqueo
- metadatos de ejecucion

La doble confirmacion es obligatoria para acciones de brazo simuladas y queda
representada en `required_confirmations=2`. Un cliente no debe convertir
`auto_confirm=true` en doble confirmacion.

## Mocks obligatorios

- `mock_hri_input`
- `mock_go2_bridge`
- `mock_d1_bridge`
- `mock_robot_state`
- `mock_execution_feedback`

## Regla

Si una interfaz existe, debe existir tambien un mock que la implemente con la misma firma y el mismo comportamiento contractual basico.

## Interfaces runtime y de seguridad (estado 2026-07-13)

Ademas del contrato HRI minimo, el sistema expone estas interfaces, todas usadas por la UI canonica (Centro de Control, `/control`):

- `GET /api/action-contract`: catalogo auditado de 23 acciones ejecutables y perfiles.
- `GET /api/runtime/action-state` y `GET /api/runtime/events` (SSE): estado de la accion en curso publicado por ROS en el topic `/tfg/hri/action_state` (fases `accepted -> dispatching -> navigating -> dwell -> completed/failed/blocked/canceled/emergency_stopped`). Cada evento lleva el `command_id` trazable extremo a extremo (servicio -> orquestador -> topic -> adaptador -> action_state).
- `GET /api/runtime/motion-safety`: snapshot del topic ROS
  `/tfg/go2/motion_safety_state`, con disponibilidad de movimiento y
  navegacion, razones de bloqueo, entradas recibidas y salud del monitor. Es
  observabilidad de gates en vivo, no un endpoint para armarlos ni para mover.
- `GET /api/perception/inventory`: inventario semantico publicado en
  `/tfg/perception/detections`, health desde `/tfg/perception/health` y decision
  de cobertura vigente. En `lab_discovery` parte de inventario controlado por
  semilla; en robot real la fuente primaria es la camara orbital externa cuando
  esta saludable/calibrada; la camara Go2 es auxiliar de diagnostico. La
  cobertura combina YOLO26 + profundidad/LiDAR + TF local.
- `POST /api/perception/scan-review`: revision presencial efimera del barrido real (`scan_coverage_complete` + `operator_accepted`). Reiniciar el gateway invalida esa aceptacion. No habilita movimiento por si sola: el gate tambien exige inventario 3D fresco y health `READY`.
- `GET /api/environment`: fusiona zonas conocidas, objetos de mapa y objetos percibidos. Mantiene `known_zones` para compatibilidad y anade el bloque `perception` con resumen de clases, colores, ambiguedades y recuentos.
- `GET /api/runtime/policy`: listas canonicas de acciones largas, prioritarias y fases ocupadas, que la UI fusiona para no divergir del servidor.
- `GET /api/semantic-interpreter-candidate-schema`: contrato cerrado para candidatos semanticos opcionales. Obliga a `may_publish_ros=false`, `may_call_task_manager=false`, validacion de grafo, paso por `SafetySupervisor` y `reparse_hint` auditable con frase canonica no ejecutora.
- `POST /api/semantic-interpret`: traduce texto natural a candidato JSON
  validado. Las reglas siguen siendo la primera ruta; el modelo local v8 puede
  operar como proponente en nivel `guarded_operational` y Gemini queda como
  recuperacion opcional. El endpoint no ejecuta acciones, no publica ROS y no
  llama a `TaskManager`.
- `POST /api/dialogue-turn`: mantiene `semantic_frame` como contrato cerrado del grafo y adjunta `semantic_interpreter` como evidencia no actuante del candidato interpretado. Esa evidencia se puede desactivar con `VOICE_GATEWAY_SEMANTIC_INTERPRETER_ATTACH_DIALOGUE=0` y nunca publica ROS.
- Recuperacion de texto desconocido: si `RuleIntentParser` devuelve `unknown`, el gateway puede usar `SemanticInterpreter` para generar `reparse_hint.canonical_text` y volver a parsearlo con el parser cerrado (`VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVER_UNKNOWN_TEXT=1`). Si la frase canonica no valida por parser, grafo o safety, no se ejecuta.
- Cola HRI server-side: `GET /api/hri/queue`, `POST /api/hri/queue/cancel`, `POST /api/hri/queue/clear`. Registra cada orden con una FSM de ciclo de vida (previewed / awaiting_confirmation / rejected_runtime_busy / queued_after_busy / executing / completed / failed / blocked / canceled / emergency_cleared); NUNCA auto-ejecuta.
- Guard de serializacion: `POST /api/text-command` rechaza una orden normal con `409 runtime_busy` mientras el runtime real esta ocupado; `estado`, `para` y `emergencia` pasan siempre. `allow_preempt` permite el bypass explicito y auditable.
- Guard de cobertura: `POST /api/text-command` aplica la decision compartida de
  percepcion antes de seguridad/ejecucion. Un escenario simulado conocido puede
  arrancar con inventario inicial; en hardware la camara orbital fija es la
  fuente primaria si esta saludable/calibrada. Solo la perdida de cobertura o
  validacion activa una recuperacion, y un estado no apto sigue siendo
  fail-closed. El Centro consume exactamente esa decision; no reimplementa la
  politica.
- Evidencia de interaccion simulada: las acciones `push_object`, `press_button`
  y `grasp_object` solo se comunican como completadas cuando su cinemática
  simulada y `action_state` son observables. `take_snapshot` usa el frame actual
  de la camara orbital externa. Esta evidencia no acredita fuerzas, contacto ni
  manipulacion fisicos.
- Cadena de velocidad fail-closed (simulacion): `/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe`; el robot solo se suscribe a `/cmd_vel_safe`. Un keepout de costmap replica el geofence del SafetySupervisor dentro de Nav2.
- Capa Go2 real P0-P5: `UnitreeRealRuntime`, `MotionSafetyGate` y `go2_bridge`
  exponen envelopes auditados, allowlist, `StopMove`, dedupe, guards de estado y
  bridge supervisado. El bridge publica estado y auditoria en
  `/tfg/go2/command_bridge/status` y `/tfg/go2/command_bridge/audit`; su
  backend SDK2 solo permite `StopMove` y `Move` bounded. Por defecto queda en
  `dry_run` y no habilita canal fisico sin armado, perfil actuante e informe
  presencial vigente.

El bridge SDK2 no convierte esas interfaces en evidencia fisica. Para un
`Move` no-stop exige tambien autoridad HMAC, identidad anti-replay, seguridad
en vivo y una aprobacion privada, expirable y vinculada al command-set y a la
allowlist. La aprobacion presencial del command-set/firmware sigue pendiente;
`StopMove` software tampoco acredita una parada fisica. Ver el
[estado pre-laboratorio](../status/11_pre_laboratory_state_2026-07-14.md).

Todas estas interfaces tienen su equivalente verificable: tests Python (`tests/test_voice_gateway_api.py`, `test_hri_command_ledger.py`, `test_hri_action_state.py`, `test_nav2_safety_config.py`) y smokes en vivo (`smoke_hri_action_lifecycle.sh`, `smoke_nav2_safety_layers.sh`).

## Extension Go2 `action_state`

El adaptador de solo lectura `go2_bridge.action_state_adapter` publica `tfg.hri.action_state.v1`. Un envelope Go2 firmado y validado abre `accepted` con `command_id`, binding e `completion_pending=true`; no comunica completion. Un terminal `completed`, `failed` o `canceled` exige firma del bridge, identidad API/stop, binding y correlacion exactos. `completed` requiere ademas evidencia de completion fisico segun el contrato. Sin esos datos no se publica un terminal confiable. Esto documenta una regla de aceptacion, no una validacion fisica realizada.

## Extension recuperacion de cobertura e inventario

En hardware, `POST /api/perception/scan-review` enlaza una recuperacion activa de
cobertura con evidencia servidor de un scan terminal correlacionado cuando esa
recuperacion fue necesaria. La revision queda ligada a `inventory.updated_at` e
`inventory_evidence_id`; si cambia el inventario o su evidencia, se reinicia el
gateway o falla la salud, la recuperacion vuelve a ser necesaria y el sistema
permanece fail-closed. No se exige este giro en cada arranque. En
`lab_discovery` el inventario inicial y la evidencia siguen controlados por
semilla; no son medicion fisica.

## Extension semantica local-first

`GET /api/semantic-interpreter-candidate-schema`, `POST /api/semantic-interpret` y `POST /api/dialogue-turn` exponen un candidato no actuante. El parser de reglas es determinista; un backend local loopback puede proponerse antes de la recuperacion cloud. Gemini es opcional, limitado por timeout e intervalo, con fallback `rules_fallback`. El schema mantiene `may_publish_ros=false`, `may_call_task_manager=false`, validacion de grafo y paso por `SafetySupervisor` para toda salida.

## Frontera de ejecucion

`SIMULATION` y `lab_discovery` cubren simulacion, contratos HRI, inventario
inicial inmediato controlado y recuperacion de cobertura simulada. Los perfiles
`HARDWARE_*` permanecen gated: no prueban movimiento, calibracion ni completion
fisicos. El D1 completo solo esta disponible en simulacion y no tiene ruta de
conexion ni publicacion hacia hardware Go2. El primer laboratorio requiere
supervision, parada, readiness de
sensores/TF, camara orbital validada y fusion espacial local antes de cualquier
movimiento. Esta documentacion no afirma validacion fisica.

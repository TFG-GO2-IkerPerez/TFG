# Recuperacion de cobertura (observacion orbital y LiDAR acotado)

Contrato compartido para recuperar cobertura cuando la fuente visual orbital
fija deja de ser suficiente. La observacion orbital es estatica y el barrido
LiDAR solo se solicita de forma explicita y acotada; el barrido 360 no es un
requisito de arranque ni se ejecuta por defecto. Amplia la seccion de percepcion de
[06_Percepcion_sim_to_real.md](06_Percepcion_sim_to_real.md) con la pieza de
codigo concreta que decide.

## Por que

La camara orbital fija es la fuente visual primaria cuando esta calibrada,
saludable y con cobertura suficiente. La camara frontal del Go2 es auxiliar. Si
la cobertura o la validacion espacial se pierde, actuar sobre el entorno es
inseguro y poco fiable; solo entonces:

1. se activa una recuperacion acotada mediante observacion orbital estatica y,
   si procede, un barrido LiDAR explicito,
2. publica un inventario semantico (`/tfg/perception/detections`),
3. se reevalua el inventario y los gates antes de volver a habilitar acciones.

## Fuente unica de verdad

`ros2_ws/src/bridges/perception_bridge/perception_bridge/scan_gate.py` es el
contrato puro (sin ROS) que decide TANTO la ruta de voz COMO el grafo. El
adaptador `voice_gateway.scan_first` calcula edad, modo, health y revision
presencial; `/api/perception/inventory` expone la decision. El Centro de Control
consume ese resultado en `action_catalog`, sin recalcular una politica paralela.

## Fases

`ScanPhase`:

- `NEEDS_SCAN`: sin inventario util; hay que barrer.
- `SCANNING`: observacion orbital o barrido LiDAR acotado en curso.
- `SCAN_STALE`: habia inventario pero caduco (edad > umbral); re-barrer.
- `ENVIRONMENT_READY`: inventario util y fresco; acciones sobre objetos permitidas.

`scan_ready` equivale a `ENVIRONMENT_READY`.

`NEEDS_SCAN` significa que no existe inventario util o validacion vigente; no
significa que cada arranque deba ordenar un giro. Un escenario simulado conocido
puede publicar su inventario inicial y una camara orbital fija saludable evita
la recuperacion activa.

## Acciones siempre permitidas vs dependientes del entorno

`ALWAYS_ALLOWED_ACTIONS` (pasan sin barrido) son SOLO seguridad, estado,
observacion sin desplazamiento y la recuperacion de cobertura: `stop`,
`report_status`/`status`, `emergency_abort_to_safe_zone`, `explore_environment`
(la recuperacion orbital/LiDAR), `take_snapshot` (observacion) y `arm_stow` (replegar el brazo a
pose segura, sin tocar el entorno). Las acciones meta de dialogo (`cancel`,
`dialogue_reset`, `new_task`, `ask_goal`) tampoco se bloquean.

Todo lo demas es dependiente del entorno y exige scan-ready. Notablemente, tras la
revision adversaria, **la pinza `gripper_open`/`gripper_close` y `return_home`
TAMBIEN se gatean**: abrir/cerrar el efector es manipulacion fisica sobre un
entorno no mapeado, y `return_home` es navegacion (el repliegue inmediato se
canaliza por `emergency_abort_to_safe_zone`, que si esta siempre disponible).
El resto: `find_visual_target`, `approach_marker`, `go_to_pose`, `push_object`,
`grasp_object`, `press_button`, `pick_marker_object`, `inspect_marker`, patrullas,
micro-movimientos, etc.

La clasificacion es **fail-closed** y **insensible a mayusculas**: una accion
desconocida (o en otro casing) se considera dependiente del entorno y se bloquea
hasta reconocer el entorno.

## Sim vs hardware

- Simulacion: un escenario conocido publica un inventario inicial controlado;
  no necesita giro para arrancar. `lab_discovery` puede mantener exploracion
  dinamica para probar el flujo, sin prometer una coordenada Z real.
- Hardware: con `require_localized=True` el gate exige detecciones **VALIDADAS** en
  3D (`validated_count > 0`), no solo con pose. Una localizacion degradada
  (`validated=False`) o una deteccion 2D NO abre el gate (doc 06 seccion 7). El
  llamante de hardware debe ademas aportar las precondiciones del barrido:
  `perception_healthy` (de `readiness`), `scan_coverage_complete` y
  `operator_accepted`. La autorizacion final de movimiento sigue en
  `readiness`/`health` + `SafetySupervisor`.

## Frescura fail-closed

La edad del inventario es obligatoria para declarar `ENVIRONMENT_READY`: si
`inventory_age_s` es `None` (desconocida) o supera `max_inventory_age_s`, el gate
devuelve `SCAN_STALE`. Nunca se asume un inventario fresco por omision.

## Re-barrido

`must_rescan=True` fuerza `NEEDS_SCAN` aunque haya inventario: reinicio, cambio de
montaje, TF invalido o degradacion del sensor. La salud de percepcion caida
(`perception_healthy=False`) pasa a `SCAN_STALE` aunque el inventario sea
reciente.

## Como lo consumen voz y grafo

- El grafo (`action_catalog`) arranca en un nodo de reconocimiento cuando la
  decision publicada no tiene `scan_ready`, ofreciendo solo barrido y estado.
- La ruta de voz llama a `gate_action(action, inputs)` dentro de
  `POST /api/text-command`, antes de safety y ejecucion. Si `allowed is False`,
  responde `409 scan_first_blocked` con `reason` y
  `suggested_action="explore_environment"`.
- `scan_inputs_from_inventory(payload, inventory_age_s=...)` construye los inputs
  directamente desde el JSON publicado en `/tfg/perception/detections`.
- En hardware, el operador acepta o rechaza cobertura/inventario mediante
  `POST /api/perception/scan-review`; el Centro ofrece botones para repetir el
  barrido o aceptar el inventario solo cuando YOLO26/3D reporta health `READY`.

## Validacion

- Offline, sin ROS: `bash scripts/smoke_scan_first_contract.sh`,
  `bash scripts/audit_perception_inventory_contract.sh --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8`
  y `pytest tests/test_perception_scan_gate.py tests/test_perception_inventory_audit.py`.
- En vivo (Ubuntu): tras `robot, explora el laboratorio`, el inventario pasa a
  `available` con detecciones y el grafo/voz habilitan acciones sobre objetos.
- Para robot real: guardar el JSON publicado en `/tfg/perception/detections` y
  auditarlo con `--inventory-json <ruta> --mode hardware`; si no esta localizado
  y validado, el HRI debe seguir bloqueado.

## Recuperacion real acotada

En el modo real, la recuperacion usa primero la observacion orbital estatica y,
si hace falta, un barrido LiDAR explicito, finito y acotado al sector requerido.
No se trata como una orden de locomocion generica ni ordena girar la base. La
salud, frescura, TF, asociacion y autorizacion del perfil deben quedar auditadas
antes de reabrir cualquier gate dependiente del entorno.

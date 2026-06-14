# Fases de seguridad del robot real (P1-P3)

Continuacion de [06_real_movement_safety.md](06_real_movement_safety.md) (P0).
Todas estas capas son logica pura gated, validadas con tests offline, y NO tocan
la simulacion (que sigue al 100%). La validacion con el robot delante (latencias
reales, sensores, mapa) queda para la sesion de laboratorio; el codigo, la
config, los tests y la doc estan listos.

## P1 - Movimiento real seguro

### twist_mux real (arbitraje por fuente + dead-man)
`config/go2/twist_mux_go2.yaml`. Arbitra `/cmd_vel` por PRIORIDAD
(`emergency` > `manual` > `voice` > `navigation`) con un DEAD-MAN (`timeout`) por
fuente: si una fuente deja de publicar, deja de mandar; si ninguna publica, no se
emite velocidad (parada). Locks `motion_emergency_lock` y `obstacle_interlock_lock`
con `timeout: 0.0` (no caducan solos: sin auto-resume). Salida arbitrada a
`cmd_vel_arbitrated`, que el interlock de obstaculo gatea a `cmd_vel_safe` (el
unico topic que el adaptador convierte a `Move` capado). Es la version real,
analoga al `nav2_collision_monitor` de la simulacion.

### move_relative_safe(dx, dy, dyaw)
`UnitreeRealRuntime.execute_relative_move`. Aplica limites duros de desplazamiento
por perfil (clamp, sin sorpresa), sintetiza una velocidad capada en la direccion
del movimiento, marca `bounded`/`stop_after` y reusa el routing de P0
(StopMove/Move + allowlist + freshness + dedupe). Un desplazamiento clampado a ~0
se enruta a StopMove, nunca a Move(0,0,0). Limites en `relative_limits` por perfil
en `action_allowlist.yaml`.

### Obstacle interlock frontal (sin auto-resume)
`task_manager/obstacle_interlock.py`. Dada una distancia frontal (LaserScan/LiDAR),
bloquea el avance por debajo de `stop_distance_m` y queda LATCHED: no se rearma
solo aunque el obstaculo desaparezca. El avance tambien se bloquea sin lectura
fresca (fail-safe). Rearme solo con `acknowledge_clear()` explicito y distancia
segura (histeresis `clear_distance_m`). Parada/retroceso/giro nunca se bloquean.

### Catalogo verificado de topics WebRTC en el preflight
`config/go2/webrtc_topics_catalog.yaml` + `tools/go2_webrtc_preflight.py`
(read-only, nunca publica). Clasifica observacion vs control y exige que todo
topic de control este marcado `do_not_publish_directly`. Integrado en
`scripts/go2_lab_static_readiness.sh` como fase de solo lectura.

## P2 - SLAM y mapeo del laboratorio

### Go2SlamAdapter (enum cerrado, jamas strings libres)
`task_manager/go2_slam_adapter.py`. El `uslam_server` se controla por
`rt/uslam/client_command` con strings `module/action[/args]` (sin api_id, a
diferencia de Sport Mode). El adaptador SOLO permite pares (module, action) de un
catalogo cerrado (`mapping`/`localization`/`navigation`) y sanea los argumentos
(sin barras/espacios/inyeccion). Estados de navegacion mapeados a un enum cerrado
(`REACHED`, `NO_PATH`, `TIMEOUT`, `GOAL_OCCUPIED`, ...). Por defecto no publica;
el bridge supervisado es el unico camino al robot.

La navegacion real mapeada solo se habilitara con: mapa validado + localizacion +
geofence real + parada probada + rosbag.

### Benchmark de parada estilo PawAI
`tools/stop_benchmark.py`. Calcula de forma pura: falsos-negativos de parada
(deben ser 0) y latencia P95/max/media. En el laboratorio se alimenta del log de
auditoria (StopMove) y de `sportmodestate` (instante en que la velocidad cae a 0).

## P3 - Percepcion como observacion (nunca decisor)

`task_manager/perception_observation.py`. Frontera que garantiza en codigo el
principio del TFG: ningun VLM/YOLO/ArUco acciona el robot. La percepcion solo
produce `PerceptionObservation` inmutables (objetos + confianza); `to_command()`
lanza siempre. El `ObservationGate` filtra por confianza minima y solo emite
observaciones. El grafo HRI cerrado DECIDE y el SafetySupervisor valida.

## Contrato del bridge (stub testeable)

`ros2_ws/src/bridges/go2_bridge` es ya un paquete ROS2 Python con el contrato del
bridge implementado y testeado, pero SIN conexion real. `EnvelopeTranslator` mapea
el envelope que emite el runtime (topic fijo `/tfg/go2/high_level_command`) a un
`VendorCommand`: Sport (`rt/api/sport/request` con api_id) o uSLAM
(`rt/uslam/client_command`). Re-valida de forma independiente (topic fijo,
`vendor_routing` presente, acrobacias bloqueadas: defensa en profundidad).

No publica por defecto: `UnimplementedBridgePublisher.publish()` lanza a proposito.
`DryRunBridge` prueba el flujo completo sin robot. Validado en
`tests/test_go2_bridge_translator.py`, que traduce el envelope REAL del runtime
(end-to-end runtime -> bridge).

### Esqueleto del publisher real (`webrtc_publisher.py`)

`WebRtcBridgePublisher` implementa todo el contrato salvo la conexion fisica:
`build_request()` (puro, testeado) produce el request del vendor (Sport
`header.identity.{id, api_id}` + `parameter`; uSLAM string) re-validando acrobacias
y api_id; `publish()` es fail-closed (re-valida, exige `armed` salvo la parada y
exige `connection`). El UNICO punto a rellenar en lab es una `BridgeConnection`
con `.send(request)` que abra el DataChannel WebRTC y cifre AES; sin credenciales en
git (`robot_ip` de `TFG_GO2_ROBOT_IP`, AES en la `connection`). Validado en
`tests/test_go2_bridge_webrtc_publisher.py` (incluye envelope real runtime ->
translator -> publisher con conexion falsa).

## Catalogo de gestos (enum cerrado)

`config/go2/gesture_catalog.yaml` documenta los gestos/posturas del Go2 con su
clase de seguridad (`safe` postura habilitada / `blocked` acrobacia-danza). Todos
marcados `do_not_publish_directly` (solo via bridge). Es la referencia HRI de "que
puede expresar el robot" y complementa al `action_allowlist` sin duplicarlo. El
validador `tools/go2_gesture_catalog.py` cruza-valida ambos: un gesto `safe` jamas
puede estar en `hard_blocked` y un `blocked` debe estarlo (si alguien edita uno de
los dos catalogos y divergen, el test falla). Validado en
`tests/test_go2_gesture_catalog.py`.

## Lo que NO se hace (decision firme)

- No firmware/root/jailbreak del Go2.
- No RL low-level ni desactivar Sport Mode.
- No conectar MCP/LLM a movimiento real.
- No migrar a Isaac/Omniverse ni a ROS2 Jazzy.
- No copiar codigo de repos sin licencia raiz (solo ideas reimplementadas).

## Creditos

- `legion1581/unitree_webrtc_connect` (MIT): catalogo Sport/api_id, topics.
- `abizovnuralem/go2_ros2_sdk` (BSD-2): patron twist_mux.
- `tfoldi/go2-webrtc` (BSD-2): confirmacion de api_id.
- `legion1581/unitree_ui` (MIT): documentacion de uSLAM.
- `roy4222/PawAI` (idea): StopMove vs Move, dedupe, benchmarks de parada.
- `botbotrobotics/BotBrain` (idea): dead-man / zero-velocity / interlock.
- `Unitree-Go2-VLM` (idea): VLM como percepcion, no como controlador.

## Validacion offline

- P1: `tests/test_go2_relative_move.py`, `tests/test_go2_obstacle_interlock.py`,
  `tests/test_go2_real_safety_layers_config.py`.
- P2: `tests/test_go2_slam_adapter.py`, `tests/test_go2_stop_benchmark.py`.
- P3: `tests/test_go2_perception_observation.py`.

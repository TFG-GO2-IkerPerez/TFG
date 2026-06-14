# Guards de estado del robot real (P4)

Capa de seguridad adicional a P0-P3 ([06](06_real_movement_safety.md),
[07](07_real_safety_phases.md)). Tres guards de estado, logica pura validada
offline, que el nodo real consulta antes de dejar pasar movimiento. Ninguno toca
la simulacion ni publica al robot; son building blocks que el bridge/nodo de
laboratorio compone. La parada (StopMove) nunca depende de ellos.

## A. Guard de salud (`robot_health_guard.py`)
A partir de un `lowstate` parseado (bateria %, temperatura maxima de motor, flag
de fallo): bloquea el movimiento si la bateria cae por debajo de `min_battery_soc`,
la temperatura supera `max_motor_temp_c` o hay `fault`. LATCHED (sin auto-resume):
rearme con `acknowledge_recovery()` solo si las lecturas vuelven a zona segura
(histeresis con los umbrales de aviso). Valores ausentes no bloquean por si mismos
(eso es del gate de freshness).

## B. Watchdog de enlace (`link_watchdog.py`)
Modela el estado del enlace WebRTC/DDS por heartbeats (llegada de
sportmodestate/lowstate) y un reloj inyectable: `CONNECTED` -> `DEGRADED`
(> `degraded_after_s`) -> `LOST` (> `lost_after_s`). En `LOST`: emergencia
(StopMove) y LATCH; no se rearma solo al volver el enlace, requiere heartbeat
fresco + `acknowledge_reconnect()`. Complementa el `command_timeout` del propio
bridge (que ya frena el robot si dejan de llegar comandos).

## C. Rate limiter de comandos (`command_rate_limiter.py`)
Intervalo minimo por tipo de comando para no saturar el buffer del DataChannel
WebRTC (lo que degradaria la latencia, incluida la de la parada). La parada
(`StopMove`) esta EXENTA: nunca se limita; su anti-rafaga es el dedupe del runtime.

## D. Guards diferidos (P5)

- **Geofence sobre odom** (`odom_geofence.py`): comprueba la posicion ACTUAL del
  robot (odometria real) y bloquea el movimiento que saldria del area marcada; si
  ya esta fuera, solo permite recuperar. Distinto del geofence del SafetySupervisor
  (que valida el objetivo de navegacion en simulacion).
- **Precondicion de modo** (`motion_mode_gate.py`): exige el modo Sport correcto
  (p. ej. "ai", `ai_mode_required` del bridge) antes de permitir `Move`; modo
  desconocido -> bloquea (fail-safe).
- **Gate de calidad de localizacion** (`localization_quality_gate.py`): bloquea la
  navegacion mapeada si la calidad de localizacion cae por debajo del umbral o es
  desconocida.

## Composicion en el nodo real (cadena fail-closed)

Esta composicion esta IMPLEMENTADA en `task_manager/motion_safety_gate.py`
(`MotionSafetyGate`): un compositor que recibe las barreras inyectadas y expone
`allows_move(...)`, `allows_navigation()` y `allows_stop()` (siempre True),
devolviendo una `MotionDecision(allowed, reasons)`. El rate limiter solo se
consume si ninguna otra barrera bloquea (un Move bloqueado no gasta cupo). Las
barreras no cableadas no se evaluan. El nodo de laboratorio instancia el gate con
lo que tenga y consulta antes de dejar pasar cada `Move`; la parada pasa siempre:

```
Move permitido  <=  freshness(odom) OK
                AND obstacle_interlock.allows_forward()  (si es avance)
                AND robot_health_guard.allows_motion()
                AND link_watchdog.allows_motion()
                AND command_rate_limiter.allow("Move")
                AND odom_geofence.allows_move(x, y, dx, dy)
                AND motion_mode_gate.allows_motion()
Navegacion      <= ademas localization_quality_gate.allows_navigation()
StopMove        =>  SIEMPRE permitido (nunca bloqueado por estas barreras)
```

Cualquier barrera en estado latched (interlock/health/link) exige acknowledge
explicito del operador: no hay auto-resume.

## Validacion offline
`tests/test_go2_real_state_guards.py` (15): salud (bateria/temp/fault, histeresis,
sin auto-resume), enlace (connected/degraded/lost, latch, sin auto-resume) y rate
limiter (throttle de Move, StopMove exento, intervalos por tipo).
`tests/test_go2_real_deferred_guards.py` (7): geofence sobre odom (dentro/fuera,
bloqueo de salida, recuperacion), precondicion de modo y gate de localizacion.
`tests/test_go2_motion_safety_gate.py` (8): compositor MotionSafetyGate (todas
las barreras en verde, cada una bloqueando por separado, parada siempre permitida,
el rate limiter no se consume si otra barrera bloquea, navegacion exige localizacion).

## Diagnostico offline read-only (pre-lab)

`tools/go2_diagnostics.py`: informe one-shot "esta el robot sano para moverse" a
partir de un snapshot (bateria/temperatura/fault/edad del enlace), REUTILIZANDO
`RobotHealthGuard` y `LinkWatchdog` para no duplicar umbrales (PASS/WARN/FAIL +
`motion_ready`). `tools/object_confusion.py`: matriz de confusion de percepcion
(accuracy + precision/recall por clase) como observacion pura para reportar la
calidad del reconocimiento. Ninguno conecta ni publica. Tests:
`tests/test_go2_diagnostics.py` (6) y `tests/test_go2_object_confusion.py` (4).

## Creditos
- `legion1581/unitree_webrtc_connect` (MIT), `abizovnuralem/go2_ros2_sdk` (BSD-2):
  catalogo de lowstate y gestion de conexion.
- `roy4222/PawAI` (idea): seguridad ante perdida de enlace y backpressure del
  DataChannel.

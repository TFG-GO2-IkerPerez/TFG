# Plan de pruebas

## Nivel 1. Host rapido

- `pytest`
- `py_compile`
- `audit_docs_links.sh` y `audit_public_repo.sh`
- hooks `pre-commit` y `pre-push`

## Nivel 2. Docker

- build de la cadena de imagenes
- `docker compose config`
- smoke del gateway mock
- inventario de imagenes TFG y poda selectiva de residuos `<none>`

## Nivel 3. ROS 2

- `colcon build` rapido en `dev-shell`
- smoke del orquestador mock
- suite Python completa: `.venv/bin/python -m pytest tests -q` (incluye `test_nav2_safety_config.py`, que blinda offline la cadena fail-closed `/cmd_vel_safe` + keepout)
- `smoke_nav2_sim.sh` en mapa conocido y SLAM; ambos exigen topics `/scan`,
  `/odom`, `/cmd_vel`, `/tf`, `/map`, nodos Nav2 activos y al menos un
  `LaserScan` real. En el cierre grafico se repite con `--gui`.
- `smoke_perception_inventory.sh`, auditoria determinista del inventario y tests
  focalizados de fusión camara-LiDAR antes de arrancar el stack integrado.
- arrancar simulacion (`run_voice_nav2_demo.sh --backend mock --headless --no-browser --scenario lab_semantic`) y, con ella viva, los smokes secuenciales:
  - `smoke_hri_action_lifecycle.sh` (fases reales del action_state)
  - `smoke_voice_nav2_motion.sh`, `smoke_voice_nav2_contract.sh`, `smoke_voice_nav2_action_catalog.sh`
  - `smoke_voice_nav2_object_goals.sh` (objetos interactuables: botella, pelota, caja y boton con metas Nav2 alcanzables; repliega a zona segura entre objetos para evitar rutas rozando obstaculos ya inspeccionados)
  - `smoke_nav2_safety_layers.sh` (cadena fail-closed + keepout; goal fuera del geofence rechazado por Nav2)
  - `smoke_hri_safety_invariants.sh` (stop/emergencia siempre pasan; orden normal -> 409 durante navegacion)
  - `smoke_voice_nav2_stress.sh` (geofence, abort, racha contradictoria, rosbag2 MCAP)
  - `smoke_simulation_visible_interactions_live.sh` (sobre el mismo runtime ya
    arrancado: verifica aproximacion por odometria, desplazamiento de pelota,
    pulsacion visible, agarre/liberacion de botella, captura orbital y que una
    orden posterior vuelva a ser aceptada)
- Centro de Control: `smoke_tfg_control_center.sh` y, con sesion grafica, `smoke_tfg_control_center_graphical.sh`
- contrato del interprete semantico y sus fallbacks sin modelo/red:
  `smoke_semantic_interpreter_contract.sh`, `smoke_semantic_gemini_config.sh` y
  `smoke_semantic_local_model_config.sh`.
- estado de gates de movimiento y bridge Go2 sin hardware:
  `.venv/bin/python -m pytest tests/test_go2_live_motion_safety.py
  tests/test_motion_safety_events.py tests/test_go2_command_bridge_launcher.py -q`,
  `smoke_go2_real_safety_offline.sh` y `smoke_go2_command_bridge.sh`.

El cierre reproducible de los niveles 1 a 3 se ejecuta desde la sesion grafica
Ubuntu con una sola orden:

```bash
./scripts/validate_simulation_release.sh
```

El gate es secuencial, no toca el robot fisico, conserva logs y resumen en
`var/simulation_release/` y falla si quedan procesos ROS/Gazebo/RViz o puertos
del stack. Tambien compara contenedores con el inventario inicial para detectar
residuos creados por la validacion. Las interacciones visibles forman parte del
gate, por lo que un `completed` sin efecto Gazebo observable no acredita el
release. `--headless-only` permite una prevalidacion por SSH, pero no acredita
el cierre grafico final.

## Nivel 4. Hardware (gated, robot real)

- preparacion sin robot (validable hoy): `validate_go2_real_adapter_contract.sh`, `go2_lab_static_readiness.sh --no-preflight --no-ping --no-probe`, `smoke_go2_lab_safe_rehearsal.sh`, `smoke_go2_command_bridge.sh` y `go2_lab_day.sh prepare`
- con robot y red reales: `preflight_go2_ethernet.sh`, `go2_lab_static_readiness.sh --interface "$TFG_GO2_INTERFACE"`, `run_go2_lab_safe_voice.sh`; la interfaz se detecta en ese host y se guarda en `~/.config/tfg/ros_lab.env`, no se presupone un nombre de NIC.
- `HARDWARE_SAFE_LAB` permite observabilidad, `StopMove`/abort y captura de
  camara; bloquea movimiento, navegacion, brazo y tareas autonomas. Los perfiles
  actuantes `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y
  `HARDWARE_FULL_LAB` solo se seleccionan de forma explicita y siguen sujetos a
  confirmaciones, gates de estado en vivo, bridge armado e informe presencial;
  ningun movimiento real queda autorizado por seleccionar un perfil.
- CycloneDDS en la interfaz Ethernet del Go2. El bridge Go2 SDK2 implementado es
  fail-closed y limitado a `StopMove`/`Move` bounded; D1 sigue sin bridge real
  validado.
- El gate final no se sustituye por tests: antes de abrir SDK2 se requiere el
  informe presencial vigente (maximo 15 minutos) y despues la prueba fisica de
  parada, odometria, sensores, topic y firmware descrita en
  `09_go2_real_safety_lab_validation.md`. Un `PASS` de static readiness o un
  smoke en `dry_run` son preparacion de laboratorio, no una autorizacion de
  movimiento ni evidencia de que el Go2 fisico responda.
- `go2_lab_static_readiness.sh --bridge-preflight` exige ademas una calibracion
  privada HMAC de completion fisica/odometria vigente y aprobada para el perfil
  SDK2 actuante. La plantilla versionada se rechaza; este chequeo solo lee
  archivos locales y no afecta simulation, mock ni `HARDWARE_SAFE_LAB` read-only.
- guia operativa del dia: `privado/RUNBOOK_DIA_GO2_REAL.md`.

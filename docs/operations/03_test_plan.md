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
- Centro de Control: `smoke_tfg_control_center.sh` y, con sesion grafica, `smoke_tfg_control_center_graphical.sh`

El cierre reproducible de los niveles 1 a 3 se ejecuta desde la sesion grafica
Ubuntu con una sola orden:

```bash
./scripts/validate_simulation_release.sh
```

El gate es secuencial, no toca el robot fisico, conserva logs y resumen en
`var/simulation_release/` y falla si quedan procesos ROS/Gazebo/RViz o puertos
del stack. Tambien compara contenedores con el inventario inicial para detectar
residuos creados por la validacion. `--headless-only` permite una prevalidacion
por SSH, pero no acredita el cierre grafico final.

## Nivel 4. Hardware (gated, robot real)

- preparacion sin robot (validable hoy): `validate_go2_real_adapter_contract.sh`, `go2_lab_static_readiness.sh --no-preflight --no-ping --no-probe`, `smoke_go2_lab_safe_rehearsal.sh`, `go2_lab_day.sh prepare`
- con robot y red reales: `preflight_go2_ethernet.sh`, `go2_lab_static_readiness.sh --interface enp2s0`, `run_go2_lab_safe_voice.sh`
- arranca en `HARDWARE_SAFE_LAB` (solo lectura/parada). Los perfiles `HARDWARE_MICRO_LAB` / `MAPPED_LAB` / `FULL_LAB` requieren flags `TFG_GO2_REAL_*_ENABLE` explicitos y validacion presencial; ningun movimiento real sin gates.
- CycloneDDS en la interfaz Ethernet del Go2; bridges go2/d1 como scaffolding documentado.
- guia operativa del dia: `privado/RUNBOOK_DIA_GO2_REAL.md`.

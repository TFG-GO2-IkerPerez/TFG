# Scripts del proyecto

Este directorio contiene entrypoints publicos y utilidades internas. La carpeta
esta intencionadamente mantenida compatible: muchos documentos, iconos de
escritorio y smokes llaman a rutas como `scripts/run_voice_nav2_demo.sh`.

## Entry points publicos

Usar estos como comandos estables:

- `tfg_control_center.sh`: entrada grafica principal para simulacion, robot real seguro y panel tecnico.
- `tfg_ubuntu_workstation.sh`: orquestador caliente de workstation Ubuntu.
- `run_voice_nav2_demo.sh`: demo HRI con voz/texto, Gazebo, Nav2 y RViz2.
- `stop_voice_nav2_demo.sh`: parada ordenada de la demo de simulacion.
- `emergency_stop_sim.sh`: parada extrema logica de simulacion.
- `go2_lab_day.sh`: jornada Go2 segura por subcomandos.
- `run_go2_lab_safe_voice.sh`: panel voz contra Go2 en modo read-only.
- `stop_go2_lab_safe_voice.sh`: cierre del panel Go2 seguro.
- `validate_hri_offline_release.sh`: gate offline sin robot ni GUI.
- `smoke_tfg_control_center.sh`: smoke headless del Centro de Control, incluyendo start/stop de simulacion y limpieza de procesos.
- `smoke_tfg_control_center_graphical.sh`: smoke desde GNOME para validar apertura nativa de Gazebo/RViz2.
- `audit_public_repo.sh`: auditoria previa a abrir el repo a revisores.
- `audit_docs_links.sh`: auditoria de enlaces Markdown internos en `docs/` y `README.md`.
- `audit_script_syntax.sh` / `audit_script_syntax.ps1`: sintaxis de scripts shell y PowerShell.
- `install_v2_visualizacion_desktop.sh`: iconos V2 de escritorio Ubuntu.

## Tests y gates sin bloqueo

Para validar el gateway sin levantar ROS ni esperar discovery DDS:

```bash
VOICE_GATEWAY_TRANSCRIBER=mock \
VOICE_GATEWAY_USE_ROS_ORCHESTRATOR=0 \
python -m pytest tests/test_voice_gateway_api.py -ra -vv --maxfail=1 --durations=20
```

`validate_hri_offline_release.sh` fuerza ese mismo modo offline y envuelve
pytest, baseline y TTS con timeouts. Si se quiere la suite completa, usar
`TFG_RELEASE_PYTEST_SCOPE=all`; por defecto se ejecuta el scope rapido para no
dejar procesos silenciosos.

## Familias

| Familia | Patron | Uso |
|---|---|---|
| Arranque | `bootstrap_*`, `configure_*`, `source_*` | preparar host, ROS, red o entorno |
| Ejecucion | `run_*`, `stop_*`, `down_*` | levantar o parar servicios |
| Validacion | `doctor_*`, `smoke_*`, `validate_*`, `audit_*` | evidencias y gates |
| Go2 | `go2_*`, `preflight_go2_*`, `record_go2_*` | laboratorio real seguro |
| Simulacion | `smoke_voice_nav2_*`, `smoke_nav2_safety_layers.sh`, `generate_tfg_semantic_world.sh`, `smoke_tfg_semantic_world.sh` | Gazebo, Nav2, RViz2, escenarios `lab_*`, cadena de seguridad `/cmd_vel_safe` + keepout |
| Observabilidad | `run_foxglove_bridge.sh`, `bootstrap_observability_tools.sh` | Foxglove Bridge, rosbag2 MCAP, PlotJuggler |
| ROS util | `rosbag_*`, `emergency_stop_sim.sh` | evidencia y parada |
| Windows | `*.ps1` | wrappers equivalentes para Windows/PowerShell |

La simulacion visual acepta un escenario runtime sin modificar assets
versionados:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper --scenario lab_interaction
```

Valores soportados: `lab_basic`, `lab_semantic`, `lab_obstacles`,
`lab_interaction`, `lab_discovery` y `lab_stress`. El default estable sigue siendo
`lab_semantic`.

`lab_discovery` representa el uso final de laboratorio abierto: sin paredes
centrales, con objetos cercanos colocados por semilla y cantidad configurable
por encima del conjunto obligatorio de discovery.
Para inspeccionar el inventario antes de lanzar Gazebo:

```bash
python3 tools/preview_lab_discovery_inventory.py --seed 77 --min-objects 8 --max-objects 8
TFG_DISCOVERY_SEED=77 TFG_DISCOVERY_MIN_OBJECTS=8 TFG_DISCOVERY_MAX_OBJECTS=8 \
  ./scripts/run_voice_nav2_demo.sh --backend mock --scenario lab_discovery
```

## Centro de Control

El uso recomendado para exposicion tecnica y operacion diaria es:

```bash
./scripts/tfg_control_center.sh
```

Este lanzador abre `http://127.0.0.1:8010/control` y desde ahi se pueden iniciar
simulaciones, abrir Gazebo/RViz2/rqt, activar modo Go2 seguro, configurar
`ROS_DOMAIN_ID`/CycloneDDS/perfil hardware, lanzar doctors, grabar `rosbag2`,
consultar logs, parar procesos y generar evidencias. Los scripts existentes
siguen siendo compatibles y pasan a funcionar como backend interno del Centro.

El Centro mantiene registro de procesos y herramientas nativas abiertas desde la
web, las cierra al parar o cambiar de modo, reconcilia estados antiguos que
hayan quedado en `var/control_center/state.json` y permite generar paquetes de
evidencia con tests seleccionados mas diagnostico Git/Docker/ROS. Los modos
reales avanzados se arman desde la UI con confirmaciones explicitas; el modo por
defecto sigue siendo `HARDWARE_SAFE_LAB`.

## Percepcion YOLO26 real

La captura de dataset es read-only: suscribe camara o copia imagenes locales, no
publica movimiento ni descarga modelos:

```bash
./scripts/capture_yolo26_lab_dataset.sh \
  --session-config config/perception/templates/capture_session.yaml \
  --output /ruta/capturas/yolo26-lab-run01
```

La preparacion descarga dependencias/pesos solo de forma explicita. El runtime no
descarga nada:

```bash
TFG_ULTRALYTICS_SPEC="ultralytics==<version-validada>" \
./scripts/prepare_yolo26_perception.sh
./scripts/export_yolo26_perception.sh \
  /ruta/best.pt /ruta/evaluation.json /ruta/acceptance.json \
  .deps/perception/deployment onnx
```

`prepare_yolo26_perception.sh` deja `perception-env-lock.json` y
`perception-python.lock.txt`. Usa `--upgrade-deps` solo para abrir una nueva
comparativa controlada de dependencias.

Para perfiles reales con movimiento, configura el artefacto y su manifiesto:

```bash
export TFG_YOLO26_WEIGHTS="$PWD/.deps/perception/deployment/yolo26_lab.onnx"
export TFG_YOLO26_DEPLOYMENT_MANIFEST="$PWD/.deps/perception/deployment/deployment_manifest.json"
```

`HARDWARE_SAFE_LAB` permite pesos no aceptados exclusivamente para observacion y
calibracion read-only. Los perfiles `MICRO`, `MAPPED` y `FULL` fallan antes de
arrancar ROS si falta el manifiesto o el hash no coincide.

## Regla de layout

No mover scripts publicos sin wrapper de compatibilidad. Antes de reorganizar
fisicamente:

1. crear destino nuevo (`scripts/<familia>/...` o `scripts/lib/...`),
2. dejar wrapper en la ruta antigua,
3. actualizar docs/iconos/tests,
4. pasar `audit_repository_structure.sh`,
5. pasar `validate_hri_offline_release.sh`,
6. pasar `audit_docs_links.sh` y `audit_public_repo.sh`,
7. solo entonces retirar rutas antiguas en una version posterior.

## Politica de nombres

- `run_*`: arranca un flujo usable por el usuario.
- `stop_*` o `down_*`: detiene un flujo.
- `doctor_*`: inspecciona entorno y dependencias.
- `smoke_*`: prueba funcional corta y repetible.
- `validate_*`: gate estricto de aceptacion.
- `audit_*`: revisa contratos/documentos/evidencias.
- `bootstrap_*`: instala o prepara una fase.

## Estado recomendado

La organizacion inmediata debe ser documental y auditable. La migracion fisica
de carpetas queda como refactor independiente, porque el estado actual ya esta
validado y publicado con rutas estables.

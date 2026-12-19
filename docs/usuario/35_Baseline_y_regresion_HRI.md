# Baseline y regresion HRI sin robot

Estado: **2026-06-01**.

## Objetivo

Este documento congela la base minima que debe seguir funcionando antes de
aceptar cambios en el asistente HRI. La fase no toca el Go2 real: valida voz,
contratos, grafo conversacional, seguridad, simulacion y ruta sim-to-real en
modo auditado.

## Baseline estable

La fuente maquina-legible de la baseline es:

```text
config/hri/simulation_baseline.json
```

La API la expone en:

```text
/api/simulation-baseline
```

La consola `/demo` la muestra como bloque `Baseline estable de simulacion`, con
stack congelado, checklist de regresion, escenarios e invariantes de seguridad.
La baseline actual incluye:

- FastAPI Voice Gateway con panel `/demo`;
- ASR `mock` para smokes y `faster-whisper` para microfono local;
- TTS con Piper local como unica voz automatica (sin fallback del navegador; si Piper no da audio se muestra texto);
- ROS2 Humble con CycloneDDS;
- Gazebo + perfil visual Go2 + base diferencial oculta + Nav2 + RViz2;
- brazo Z1 como proxy visual D1-T exclusivamente en simulación; TurtleBot3 solo
  como fallback explícito `turtlebot_legacy`;
- mapa semantico oficial `tfg_semantic_lab.world` + `tfg_semantic_demo.yaml`;
- camaras, ArUco y brazo D1 como mocks ROS sustituibles;
- `SafetySupervisor` con geofence, velocity clamp, parada extrema y perfiles;
- `TaskManager` con runtime inyectable;
- contrato sim-to-real separado en `simulation`, `lab_safe`, `lab_micro`,
  `lab_mapped`, `lab_arm` y `lab_full`;
- adaptador Go2 real en `audit_log` por defecto, sin publicar hardware.

## Regresion rapida obligatoria

Antes de tocar UI, grafo, parser, seguridad o contratos:

```bash
./scripts/smoke_hri_baseline.sh
```

El script imprime cada paso con `INICIO/PASS/FAIL`, duracion y ruta de log. No
debe quedarse silencioso durante minutos. Los logs quedan en:

```text
var/baseline_smoke/YYYYMMDD-HHMMSS/
```

Cada subprueba tiene timeout por defecto de 180 segundos. Se puede ajustar:

```bash
TFG_SMOKE_STEP_TIMEOUT=300 ./scripts/smoke_hri_baseline.sh
```

Si falla, se corrige el primer fallo antes de lanzar Gazebo o robot real.

La checklist rapida versionada en `/api/simulation-baseline` fija estos pasos
minimos:

1. lanzar demo sin robot;
2. mover base simulada;
3. inspeccionar con camaras/ArUco/D1 mock;
4. auditar catalogo completo de acciones;
5. ejecutar stress de seguridad;
6. pasar el gate offline agregado.

## Checklist manual corta

En Ubuntu local, para revisar que la demo visual sigue siendo presentable:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper
```

Luego comprobar:

1. La web `/demo` abre y muestra modo activo, texto reconocido e intencion. La
   banda superior `Estado operativo` debe cambiar de forma visible entre
   `LISTO`, `ESCUCHANDO`, `INTERPRETANDO`, `ESPERANDO CONFIRMACION`,
   `EJECUTANDO`, `BLOQUEADO` y `EMERGENCIA`.
2. El boton rojo de parada extrema esta visible.
3. El selector `SIMULATION/LAB_SAFE/LAB_MICRO/HARDWARE` se ve en la parte alta
   y marca el runtime activo sin cambiar variables de entorno.
4. El bloque `Herramientas operativas y laboratorio` carga lanzadores desde
   `/api/operator-launchers`: RViz, Gazebo, parada extrema, mapas, smokes, logs
   y Go2 seguro.
5. El bloque `Baseline estable de simulacion` carga `/api/simulation-baseline`
   y muestra stack, smokes, escenarios e invariantes.
6. El bloque `Acciones disponibles y bloqueadas ahora` carga
   `/api/action-availability`; al seleccionar `LAB_SAFE` deben verse acciones
   de lectura/parada disponibles y movimiento/navegacion/brazo bloqueados. Cada
   accion debe mostrar motivo, riesgo, requisitos y siguiente paso operativo.
7. El boton `Modo exposicion` simplifica la pantalla para compartirla en una
   sesion tecnica: deja voz, decision, seguridad, runtime, capacidades y comandos.
8. El bloque `Timeline operativo` muestra eventos con resultado, secuencia
   confirmada, accion, fuente, modo, hora, duracion y enlaces de evidencia.
9. RViz2 abre con robot, TF, odom, marcadores, zonas y camaras mock.
10. Gazebo carga el laboratorio semantico.
11. `robot, avanza medio metro` mueve el robot simulado y se ve en Gazebo/RViz.
12. `robot, para` detiene el robot.
13. `robot, busca la pelota naranja` genera una tarea permitida.
14. `robot, empuja la botella verde` queda bloqueado por objeto fragil.
15. `robot, captura una foto` ejecuta una accion de vision mock/lectura.
16. `robot, vuelve a zona segura` ejecuta ruta segura o aborta si no hay Nav2.

## Tests profundos

Cuando se cambie navegacion, mapas o seguridad:

```bash
./scripts/smoke_voice_nav2_motion.sh
./scripts/smoke_voice_nav2_contract.sh
./scripts/smoke_voice_nav2_action_catalog.sh
./scripts/smoke_voice_nav2_stress.sh
```

Cuando se cambie lenguaje, grafo o affordances:

```bash
./scripts/smoke_hri_dialogue_scenarios.sh
./scripts/smoke_hri_dialogue_playbooks.sh
./scripts/smoke_hri_coverage_matrix.sh
./scripts/smoke_hri_utterance_eval.sh
```

`smoke_hri_coverage_matrix.sh` tambien exporta una evidencia offline de la
matriz cerrada de acciones, perfiles y affordances:

```text
var/reports/hri_contract_audit/latest.json
var/reports/hri_contract_audit/latest.md
```

Ese informe se puede abrir antes de una sesion tecnica para demostrar que el sistema no
depende de un LLM operativo ni de decisiones improvisadas: todas las acciones
ejecutables tienen ejemplos, perfiles y adapter, y cada objeto tiene acciones
permitidas/bloqueadas.

Para cierre offline completo sin robot ni GUI:

```bash
./scripts/validate_hri_offline_release.sh
```

Ese gate usa por defecto una suite Python acotada y visible, no un `pytest`
silencioso de todo el repositorio. Ajustes utiles:

```bash
TFG_RELEASE_PYTEST_TIMEOUT=600 ./scripts/validate_hri_offline_release.sh
TFG_RELEASE_PYTEST_SCOPE=all ./scripts/validate_hri_offline_release.sh
TFG_RELEASE_HEARTBEAT_SECONDS=10 ./scripts/validate_hri_offline_release.sh
```

El gate de release imprime un latido periodico mientras una comprobacion externa
sigue activa y muestra la ultima linea disponible de su log. Esto permite
distinguir una prueba costosa de un proceso bloqueado sin esperar a que expire el
timeout.

## Politica de robot real

Esta baseline no habilita movimiento real. Para Go2:

- `HARDWARE_SAFE_LAB` es lectura, camara, rosbag, dialogo y parada logica;
- `HARDWARE_MICRO_LAB` exige activacion explicita presencial;
- `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y `HARDWARE_FULL_LAB` son perfiles
  implementados como contrato, no permiso automatico para publicar al robot;
- `HARDWARE_FULL_LAB` tambien exige confirmacion humana para movimiento base
  real; no hereda los permisos sin confirmacion de la simulacion;
- el transporte por defecto sigue siendo `audit_log`.

## Criterio de aceptacion

Un cambio queda aceptado solo si:

- `smoke_hri_baseline.sh` pasa;
- `git diff --check` pasa;
- la documentacion publica afectada queda actualizada;
- no introduce dependencia de LLM para controlar ROS;
- no mezcla rutas grandes de Gazebo con el perfil real seguro del Go2.

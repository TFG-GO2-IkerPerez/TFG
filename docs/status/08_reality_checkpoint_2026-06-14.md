# Checkpoint de realidad - 2026-06-14

## Estado real del proyecto

`main` es la base publica estable para dos frentes:

1. simulacion/HRI sin robot real, ya usable y validada en Ubuntu nativo;
2. preparacion offline de seguridad Go2 real P0-P5, integrada y testeada, pero
   todavia sin validacion fisica.

La funcionalidad de producto se opera desde el Centro de Control. El gateway de
voz, el grafo HRI, el runtime ROS y los visualizadores nativos siguen separados
por modo para no mezclar rutas grandes de simulacion con el robot real.

## Cerrado en `main`

- HRI conversacional por grafo cerrado, sin LLM controlando ROS.
- Router semantico determinista con `semantic_frame`.
- Cola de acciones, confirmaciones, anti-replay, half-duplex y parada extrema.
- Centro de Control como UI canonica; `/demo` queda como panel avanzado.
- Simulacion Gazebo/Nav2/RViz con escenarios `lab_*`.
- Seguridad simulada fail-closed: `/cmd_vel -> collision_monitor -> /cmd_vel_safe`.
- Mocks ROS sustituibles para camara, ArUco, entorno y brazo D1.
- Go2 real P0-P5 como software offline/gated:
  - parada `StopMove`,
  - allowlist por perfil,
  - dedupe,
  - freshness,
  - micro-move capado,
  - interlock,
  - SLAM adapter por enum cerrado,
  - percepcion como observacion,
  - `MotionSafetyGate`,
  - health/link/rate/geofence/mode/localization guards,
  - bridge supervisado sin publicacion peligrosa por defecto,
  - catalogo cerrado de gestos Go2 validado contra el allowlist,
  - diagnostico offline read-only de salud/enlace,
  - matriz de confusion de percepcion como observacion, no como decisor.
- Gates offline y smokes sin robot.
- CI en `main` con `pre-commit run --all-files` antes de publicar imagenes y smoke
  offline Go2 real disponible en `scripts/smoke_go2_real_safety_offline.sh`.

## No cerrado todavia

- Movimiento fisico del Go2.
- Confirmacion de `api_id` contra el firmware del robot real.
- Latencia P95 de parada fisica.
- Topics reales definitivos de lowstate/sportmodestate/lidar/camara.
- Mapa real del laboratorio y localizacion estable.
- Publisher real del bridge Go2.
- Vision inteligente real; por ahora es observacion o mock.
- Brazo D1 real con MoveIt validado.
- Evaluacion con usuarios no expertos.

## Frontera sim-to-real

La simulacion puede ejecutar rutas amplias y escenarios ricos. El robot real no
hereda esas rutas: empieza en `HARDWARE_SAFE_LAB`, donde solo se permite
observabilidad, snapshot/camara si el bridge existe, rosbag, estado, voz y
parada. `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y
`HARDWARE_FULL_LAB` existen como perfiles de software, pero requieren evidencia
presencial, flags explicitos y checklist de laboratorio antes de publicar nada
fisico.

## Criterio para nuevas capacidades

Una capacidad nueva debe cumplir antes de llegar a `main`:

1. contrato cerrado y documentado,
2. tests unitarios de parser/gateway/safety/runtime,
3. smoke offline sin robot si aplica,
4. evidencia en Ubuntu nativo,
5. documentacion actualizada,
6. sin artefactos privados ni logs en Git,
7. si toca hardware real, modo `audit_log` primero y publicacion real solo con
   gates presenciales.

## Riesgos abiertos

- La parte Go2 real esta bien preparada offline, pero un `api_id`, topic o modo
  de firmware distinto puede invalidar la capa de publicacion fisica.
- El robot real solo debe pasar de `audit_log` a publisher real tras completar
  `docs/operations/09_go2_real_safety_lab_validation.md` con rosbag.
- La cobertura CI-gate ya esta integrada en `main`; el riesgo residual es que los
  gates locales/CI sigan ejecutandose antes de cada cambio que toque seguridad
  real.
- La documentacion historica es extensa; este checkpoint y `CURRENT_STATUS.md`
  son la entrada principal para interpretar el estado actual.

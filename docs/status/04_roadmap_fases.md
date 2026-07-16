# Roadmap maestro del TFG

## Fecha de corte

Estado reconciliado con el arbol de trabajo y la evidencia local el
**2026-07-16**. El entorno canonico es Ubuntu nativo con ROS2 Humble y
CycloneDDS. El roadmap separa los objetivos actuales de software/simulacion y
prelaboratorio del siguiente objetivo presencial; no declara validacion fisica
sin artefacto.

## Fase actual

**Software, simulacion y prelaboratorio preparados para release.** HRI y
simulacion estan disponibles offline; scan-first medido, `action_state` firmado
gestionado y la readiness Go2 no actuante tienen contratos locales. El estado
PASS de un commit concreto lo determina el release canonico exact-HEAD. El Go2
real permanece en observacion read-only; movimiento, parada fisica, mapa, DDS
de campo, SDK2 y D1 siguen pendientes de validacion presencial.

La entrada operativa es el Centro de Control. `HARDWARE_SAFE_LAB` observa y
permite la parada software disponible, pero no autoriza navegacion ni
movimiento. La readiness inspecciona contratos y observabilidad sin publicar
control al robot.

## Estado por bloque

| Bloque | Estado actual | Limite que sigue vigente |
| --- | --- | --- |
| HRI, reglas, grafo y `SafetySupervisor` | Implementado y verificable offline | Parser, grafo, supervisor y `TaskManager` conservan la ejecucion |
| Resultado de accion | `action_state` es la verdad; adaptador gestionado firmado comprobable | Solo `completed` permite comunicar exito; no prueba completitud fisica |
| Scan-first | Evidencia medida de barrido, inventario y salud | La UI no puede aceptar evidencia obsoleta ni habilita movimiento |
| Modelo local v8 | `guarded_operational`, reglas primero | No actuante; activacion exact-HEAD espera evidencia limpia nueva 3x |
| Evaluacion v8 anterior | 81/83, schema y seguridad 100 %, 0 inestables | Holdout consumido; no es promocion estricta ni evidencia del HEAD actual |
| ASR/TTS | Rutas locales preparadas | Confirmar host antes de sesion; sin descargas en runtime |
| YOLO26 local | Preload y observacion preparados | Dataset fisico, calibracion y aceptacion de hardware pendientes |
| Camara Go2 | Bridge 2D read-only | Sin calibracion, `CameraInfo`, TF y sincronizacion no habilita 3D ni movimiento |
| Gate offline y simulacion | Release v2 exige graficos, scan-first y limpieza | Solo la evidencia exact-HEAD vigente acredita PASS |
| Readiness Go2 | Local contracts reforzados y fail-closed | No actuante; sin permiso de movimiento ni telemetria de campo validada |
| Go2 bridge | SDK2 fail-closed; default `dry_run` | Sin envio SDK2 real validado ni parada fisica acreditada |
| Mapa/localizacion y D1 | Guards, contratos y mocks offline | Medicion y validacion presencial pendientes |

## Fases

### F0. Base Ubuntu nativa y herramientas

**Estado: disponible para uso local.** Incluye ROS2 Humble, Gazebo/Nav2,
`rosbag2`, doctors, smokes, Centro de Control y rutas de auditoria. La evidencia
de esta fase es local y reproducible; no equivale a hardware homologado.

### F1. HRI, scan-first y modelo semantico

**Estado: operativo protegido.** Scan-first se ata a evidencia medida del
runtime y a un inventario posterior; `action_state` mantiene la verdad de
resultado. `SemanticInterpreter` usa reglas primero y v8 solo puede proponer
candidatos no actuantes. La siguiente activacion en el `HEAD` exacto requiere
arbol limpio, evidencia nueva y tres repeticiones completas; Gemini sigue como
recuperacion opcional y no tiene autoridad ROS ni de `TaskManager`.

### F2. Simulacion contractual y cierre grafico

**Estado: preparado para cierre reproducible.** Gazebo/Nav2, objetos,
percepcion y D1 mock, contratos y smokes permiten validar el flujo HRI sin
robot. El gate de release ya exige tanto el smoke grafico general como el
grafico scan-first del Centro de Control. `var/simulation_release/latest.json`
es la autoridad temporal y debe coincidir con el `HEAD` limpio evaluado.

### F3. Readiness Go2 no actuante

**Estado: reforzado, no cerrado.** La static readiness valida contratos locales
de flags reales fail-closed, adaptador `action_state` firmado gestionado y
scan-first/percepcion; su efecto de activacion es `none`. Puede informar
disponibilidad o ausencia de observabilidad, pero no publica control ni
autoriza movimiento.

### F4. Validacion presencial Go2

**Estado: siguiente objetivo, pendiente.** Secuencia obligatoria:

1. Confirmar interfaz, DDS, topics y sensores sin publicar control.
2. Identificar firmware, `api_id` y command-set del vendor.
3. Validar parada fisica/vendor con supervisor y registrar latencia.
4. Registrar rosbag de sensores, estado, TF y parada.
5. Medir y validar dataset/percepcion YOLO, calibracion, `CameraInfo`, TF y
   sincronizacion.
6. Revisar `tfg.go2.gate-report.v2`; solo entonces considerar un
   micro-movimiento acotado y supervisado.

### F5. Mapa, localizacion y D1

**Estado: pendiente.** Requiere geofence fisico medido, mapa/localizacion
validos, percepcion/calibracion ya acreditadas y una interfaz D1/MoveIt real
revisada. Los contratos o mocks no constituyen esas capacidades.

## Evidencia fuente

- Modelo anterior y regresion: `var/semantic/postmortem-v8/guarded-regression-current-20260714.json`.
- Activacion guarded: `var/semantic/model_promotion.json` y
  `tools/activate_guarded_semantic_model.py`.
- Cierre de simulacion: `scripts/validate_simulation_release.sh` y
  `var/simulation_release/latest.json`.
- Readiness Go2: `scripts/go2_lab_static_readiness.sh` y los informes bajo
  `var/go2_lab_safe/`.
- Contrato de gates: `config/lab/go2_gate_evidence.schema.json` y
  `scripts/go2_lab_gate_evidence.sh`.

Este documento no certifica por si solo un PASS efimero de simulacion. No hay
PASS final del laboratorio en esta fecha.

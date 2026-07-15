# Estado actual

## Fecha de corte

Estado reconciliado el **2026-07-14** sobre Ubuntu nativo. Este documento es
documentacion de estado, no un certificado de laboratorio. No hay robot
conectado ni validacion fisica adicional acreditada en este corte.

## Resumen

- HRI, reglas, grafo, `SafetySupervisor`, `TaskManager`, contratos y simulacion
  estan disponibles offline.
- El modelo local v8 esta en `guarded_operational`: reglas primero, proponente
  local y Gemini solo como recuperacion opcional. El modelo no publica ROS ni
  llama a `TaskManager`.
- La regresion v8 disponible es 81/83 casos, con schema 100 %, invariantes de
  seguridad 83/83, rechazo seguro 3/3 y 0 casos inestables. Es evidencia
  operativa consumida, no un PASS final ni una promocion estricta.
- ASR local `faster-whisper` y TTS local Piper son las rutas previstas; se debe
  comprobar disponibilidad local antes de una sesion y no descargar modelos en
  runtime.
- La camara Go2 esta limitada a observacion 2D read-only. Sin calibracion,
  `CameraInfo`, TF y sincronizacion no hay objetivo 3D ni movimiento dependiente
  de vision.
- El gate offline y el informe Go2 `tfg.go2.gate-report.v2` estan implementados.
  La readiness local mas reciente es `WARN`; los informes conservan
  `physical_motion_allowed=false` y gates supervisados pendientes.
- El bridge SDK2 existe, pero su backend por defecto es `dry_run` y su contrato
  es fail-closed. La implementacion no acredita envio SDK2 real ni parada del
  robot.

## Estados por capacidad

| Capacidad | Estado |
| --- | --- |
| Ubuntu nativo, ROS2 Humble, CycloneDDS, herramientas | Disponible localmente |
| HRI offline y simulacion ROS | Disponible para pruebas sin robot |
| SemanticInterpreter v8 | `guarded_operational`, no actuante |
| ASR/TTS local | Preparados; disponibilidad depende del host |
| Camara 2D Go2 | Read-only; calibracion pendiente |
| Red/DDS de laboratorio | Preflight no mutante preparado; no homologado |
| Telemetria real Go2 | Pendiente de sesion presencial verificable |
| SDK2 real y parada fisica | Pendientes de validacion |
| Movimiento y micro-movimiento | Bloqueados |
| Mapa/geofence/localizacion | Pendientes de medicion y validacion |
| D1/MoveIt real | Pendiente |

## Evidencia consultada

- `var/semantic/postmortem-v8/guarded-regression-current-20260714.json`:
  81/83, `schema_errors=0`, seguridad 83/83, rechazo seguro 3/3, 0 inestables.
- `var/semantic/model_promotion.json`: tier `guarded_operational`.
- `var/go2_lab_safe/static_readiness_latest.txt` y su resumen del 2026-07-14:
  readiness `WARN`, sin publicacion de movimiento.
- Informes bajo `var/go2_lab_safe/readiness_report_*/`: solo readiness de
  sesion read-only y `BLOCKED_PENDING_SUPERVISED_GATES`.

## No cerrado

Siguen sin validar: robot y red de campo, DDS/discovery, firmware y
`api_id`, topics y command-set, canal SDK2, parada fisica, sensores, rosbag,
calibracion de camara, TF, mapa, geofence, localizacion, micro-movimiento y D1.

No existe PASS final del laboratorio en esta fecha.

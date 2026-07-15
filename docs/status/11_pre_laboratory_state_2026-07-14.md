# Estado Pre-Laboratorio Go2

Fecha de contraste con el arbol de trabajo: 2026-07-14. Esta es una foto de
implementacion y limites para la proxima sesion presencial, no evidencia de una
prueba fisica del Go2. Ningun movimiento, parada fisica, telemetria de campo,
calibracion o canal SDK2 real se declara validado aqui. La evidencia local
disponible mantiene readiness `WARN`, `physical_motion_allowed=false` y gates
supervisados pendientes.

## Entrada Operativa Unica

El **Centro de Control** es la interfaz canonica: `./scripts/tfg_control_center.sh`,
`http://127.0.0.1:8010/control` y `V2 00 Centro de Control`. El panel `/demo`
del gateway sigue disponible solo como panel HRI avanzado y de compatibilidad;
no es una segunda consola de operacion. El Centro muestra diagnosticos,
evidencias locales, estado de accion, percepcion y gates, pero no convierte un
artefacto ausente, estatico o de simulacion en una aprobacion de robot real.

## Voz, Semantica Y Verdad De Ejecucion

- La ruta local prevista para voz es `faster-whisper`; el modelo se prepara
  explicitamente y el runtime no descarga modelos. Piper es el TTS local por
  defecto. Su disponibilidad se confirma en el host antes de la sesion.
- `SemanticInterpreter` usa reglas primero. El candidato local v8 de Qwen3
  1.7B esta en `guarded_operational` como proponente, nunca como ejecutor. El
  artefacto de regresion guarded vigente informa 81/83, con
  schema y seguridad al 100 %; cualquier referencia anterior a 80/83 esta
  obsoleta. No es promocion estricta ni PASS final. El holdout de ese artefacto
  esta consumido y contaminado para reevaluacion: no se repite ni se usa para
  una promocion futura; esta requiere un holdout aislado nuevo. Gemini es
  recuperacion opcional y solo lee `GEMINI_API_KEY` de `.env` local ignorado
  por Git. La clave no se escribe en comandos, docs, evidencias, logs ni
  commits.
- El modelo ve una instantanea `tfg.hri.semantic-context.v1` acotada: modo,
  perfil, fase `action_state`, gate scan-first, acciones cerradas y hasta 12
  objetos validados. Excluye coordenadas, distancia, poses, goals, imagenes,
  audio, rosbags, topicos completos y secretos.
- Un candidato es evidencia: `may_publish_ros=false` y
  `may_call_task_manager=false`. Las reglas deterministas, el grafo cerrado,
  `SafetySupervisor`, las confirmaciones y `TaskManager` mantienen toda la
  autoridad de ejecucion.
- La unica fuente de verdad sobre el resultado es `/tfg/hri/action_state`,
  visible mediante `/api/runtime/action-state` y `/api/runtime/events`. La UI
  y la voz solo pueden cerrar una accion con exito cuando la fase es
  `completed`; aceptacion, cola o propuesta no son ejecucion completada.

## Percepcion Y Telemetria

`HARDWARE_SAFE_LAB` es observacion y parada software, no navegacion ni control.
La camara sola no satisface la telemetria de seguridad: el launcher exige una
muestra fresca de estado, pose o IMU por ROS, o estado por DDS. El inventario
perceptivo es read-only hasta que exista evidencia real de sensores y gates.

La deteccion 2D no genera un objetivo navegable. Para una localizacion 3D futura
hacen falta `CameraInfo` de la resolucion operativa, calibracion RGB-depth,
extrinsecos camara-LiDAR/base, TF fresco y coherente, sincronizacion temporal y
medicion de error. La ausencia, obsolescencia o incoherencia de cualquiera
mantiene la percepcion en observacion y bloquea el movimiento dependiente de
vision. La baseline CUDA de YOLO26 pasa, pero el detector personalizado sigue
pendiente de datos reales de laboratorio etiquetados. YOLO26 no es por ello una
capacidad aprobada de laboratorio; Supervision, Zenoh y D-FINE son candidatos
futuros que requieren medida y una decision separada.

El adaptador de telemetria y el Centro pueden observar `/tfg/go2/health`, pose,
IMU, estado de movimiento y estados/auditorias del bridge. Esa observacion no
demuestra firmware compatible, latencia de parada, calidad de localizacion ni
seguridad fisica.

## Puente, Gates Y Paradas

El `go2_bridge` existe con backend `dry_run` por defecto. El backend SDK2 esta
cerrado a `StopMove` y `Move` acotado, conserva estado/auditoria y rechaza los
movimientos no-stop si falta una barrera: perfil actuante, gates vivos,
frescura, informe presencial, anti-replay, autoridad HMAC o aprobacion privada
del command-set ligada a allowlist y evidencia. La aprobacion presencial del
command-set/firmware sigue pendiente; por tanto no hay afirmacion de envio SDK2
real ni de comportamiento del robot. El esquema del informe de gates es
`tfg.go2.gate-report.v2`, pero no hay un informe presencial completo que
autorice movimiento.

La calibracion de completion fisica tambien sigue pendiente. Su flujo canonico
es `tools/go2_physical_completion_calibration.py prepare`, `sign` y `verify`,
con los entornos privados
`TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH`,
`TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE` y
`TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH`. La plantilla versionada
no autoriza movimiento. La calibracion fisica y el primer contacto con el robot
son el siguiente objetivo, siempre con operador presente y parada de emergencia
fisica accesible.

La progresion permanece bloqueada y secuencial:

1. `HARDWARE_SAFE_LAB`: observacion, telemetria, percepcion read-only y parada
   software.
2. `HARDWARE_MICRO_LAB`: solo despues de validar presencialmente parada fisica,
   command-set, puente, sensores, zona y evidencia; los primeros ensayos son
   micro-movimientos medidos.
3. `HARDWARE_MAPPED_LAB` y superiores: requieren ademas mapa/localizacion,
   calibracion/percepcion y validacion fisica independiente.

`V2 05 PARADA SOFTWARE` y `./scripts/tfg_emergency_stop.sh` solicitan el abort
logico y el frenado software disponible. `V2 20 Go2 Lab STOP` detiene la sesion
de laboratorio. Ninguno es un E-stop fisico homologado: la parada fisica/vendor
debe estar accesible, identificada y validada presencialmente antes de una fase
actuante.

## Secuencia De Manana

Estos comandos no habilitan movimiento; detenerse ante cualquier fallo y dejar
la sesion en `HARDWARE_SAFE_LAB`:

```bash
cd "$(git rev-parse --show-toplevel)"
export TFG_GO2_INTERFACE=<interfaz-ethernet-del-go2>
export TFG_GO2_GATE_SESSION="go2-lab-$(date +%Y%m%d)"
export TFG_GO2_GATE_OPERATOR="$USER"

./scripts/go2_lab_day.sh offline-release
./scripts/go2_lab_day.sh gates-init
# Registrar `PASS` solo despues de observar evidencia presencial real para estos
# cinco gates; no usar placeholders como evidencia:
# vendor_control_contract_reviewed, physical_stop_path_validated,
# rosbag_observability_active, clear_micro_area_marked, supervisor_present.
./scripts/go2_lab_gate_evidence.sh record --session "$TFG_GO2_GATE_SESSION" \
  --gate vendor_control_contract_reviewed --status PASS \
  --operator "$TFG_GO2_GATE_OPERATOR" \
  --evidence <ruta-privada> --note <nota>
./scripts/go2_lab_day.sh gates-report
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
./scripts/go2_lab_day.sh review
./scripts/go2_lab_day.sh session --interface "$TFG_GO2_INTERFACE" --backend whisper
```

El launcher `session` exige interfaz, confirmacion humana de solo lectura,
informe completo y telemetria fresca. Para una comprobacion sin abrir la sesion:

```bash
./scripts/go2_lab_day.sh static-readiness --interface "$TFG_GO2_INTERFACE"
./scripts/probe_go2_observability.sh --interface "$TFG_GO2_INTERFACE" \
  --require-telemetry
```

Referencias: [Centro de Control](../usuario/36_Centro_Control_TFG.md),
[seguridad de movimiento](../architecture/06_real_movement_safety.md),
[instantanea semantica](../architecture/13_semantic_context_snapshot.md),
[percepcion real](../operations/12_Checklist_percepcion_real.md) y
[evidencia de gates](../usuario/29_Evidencia_gates_Go2.md).

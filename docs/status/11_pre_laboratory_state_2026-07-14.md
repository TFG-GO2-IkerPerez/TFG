# Estado Pre-Laboratorio Go2

> Documento historico de preparacion. La primera caracterizacion estatica
> presencial esta registrada en
> [12_go2_lab_static_characterization_2026-07-16.md](12_go2_lab_static_characterization_2026-07-16.md).

Fecha de contraste con el arbol de trabajo: **2026-07-16**. El nombre del
archivo conserva su fecha historica, pero el contenido refleja este corte. Es
una foto de implementacion y limites para la proxima sesion presencial, no
evidencia de una prueba fisica del Go2. Ningun movimiento, parada fisica,
telemetria de campo, calibracion o canal SDK2 real se declara validado aqui.

## Objetivo actual: prelaboratorio no actuante

El **Centro de Control** es la interfaz canonica:
`./scripts/tfg_control_center.sh`, `http://127.0.0.1:8010/control` y
`V2 00 Centro de Control`. El panel `/demo` del gateway sigue disponible solo
como panel HRI avanzado y de compatibilidad; no es una segunda consola de
operacion. El Centro muestra diagnosticos, evidencias locales, estado de
accion, percepcion y gates, pero no convierte una evidencia ausente, estatica
o de simulacion en aprobacion de robot real.

## Voz, semantica y verdad de ejecucion

- La ruta local prevista para voz es `faster-whisper`; el modelo se prepara
  explicitamente y el runtime no descarga modelos. Piper es el TTS local por
  defecto. Su disponibilidad se confirma en el host antes de la sesion.
- `SemanticInterpreter` usa reglas primero. El candidato local v8 de Qwen3
  1.7B esta activado en `guarded_operational` como proponente, nunca como
  ejecutor. La regresion de cierre evalua 83 casos tres veces: 240/249 exactos,
  99,16 % de campos, schema y seguridad al 100 %, 0 inestables y p95 de
  1,15 s. No es promocion estricta y el loader exige evidencia del `HEAD`
  limpio. Gemini es recuperacion opcional y solo lee `GEMINI_API_KEY` de
  `.env` local ignorado por Git.
- El modelo ve una instantanea `tfg.hri.semantic-context.v1` acotada: modo,
  perfil, fase `action_state`, gate scan-first, acciones cerradas y hasta 12
  objetos validados. Excluye coordenadas, distancia, poses, goals, imagenes,
  audio, rosbags, topicos completos y secretos.
- Un candidato es evidencia: `may_publish_ros=false` y
  `may_call_task_manager=false`. Las reglas deterministas, el grafo cerrado,
  `SafetySupervisor`, las confirmaciones y `TaskManager` mantienen toda la
  autoridad de ejecucion.
- La fuente de verdad de resultado es `/tfg/hri/action_state`, visible por
  `/api/runtime/action-state` y `/api/runtime/events`. El adaptador gestionado
  firmado se comprueba como contrato local de readiness; la UI y la voz solo
  pueden comunicar exito cuando la fase es `completed`. Ni una firma local ni
  una aceptacion de UI prueban completitud fisica.

## Percepcion, scan-first y telemetria

Scan-first en hardware se mantiene en lectura y revision: la aceptacion exige
evidencia medida de cobertura 360, ciclo terminal de `action_state`, inventario
generado despues del barrido y salud vigente. La evidencia se calcula en el
runtime y la UI solo la compara antes de solicitar aceptacion; si cambia
`action_state`, inventario o salud se invalida. No se habilita navegacion ni
movimiento por aceptar un barrido.

`HARDWARE_SAFE_LAB` es observacion y parada software, no navegacion ni control.
La camara sola no satisface la telemetria de seguridad: el launcher exige una
muestra fresca de estado, pose o IMU por ROS, o estado por DDS. El inventario
perceptivo es read-only hasta que exista evidencia real de sensores y gates.

La deteccion 2D no genera un objetivo navegable. Para una localizacion 3D
futura hacen falta `CameraInfo` de la resolucion operativa, calibracion
RGB-depth, extrinsecos camara-LiDAR/base, TF fresco y coherente,
sincronizacion temporal y medicion de error. La ausencia, obsolescencia o
incoherencia de cualquiera mantiene la percepcion en observacion y bloquea el
movimiento dependiente de vision.

YOLO26 local esta preparado para precarga y observacion, con una camara externa
fija D455 como fuente primaria y pesos locales en el perfil permitido. El
launcher admite inventario 2D read-only cuando no se declara calibracion. Para
localizacion o movimiento exige un artefacto privado valido, fresco y con
SHA-256 coincidente; una declaracion parcial o invalida aborta. La camara frontal
Go2 solo puede activarse como diagnostico y no alimenta YOLO26. El LiDAR a bordo
conserva autoridad local de obstaculos/seguridad y no se asocia a bbox de la
camara externa. El dataset fisico etiquetado y la evidencia presencial de
sensores siguen pendientes; por tanto no es una capacidad fisica aprobada ni
habilita objetivos de movimiento.

## Puente, readiness y paradas

El `go2_bridge` existe con backend `dry_run` por defecto. El backend SDK2 esta
cerrado a `StopMove` y `Move` acotado, conserva estado/auditoria y rechaza los
movimientos no-stop si falta una barrera: perfil actuante, gates vivos,
frescura, informe presencial, anti-replay, autoridad HMAC o aprobacion privada
del command-set ligada a allowlist y evidencia. La aprobacion presencial del
command-set/firmware sigue pendiente; por tanto no hay afirmacion de envio
SDK2 real ni de comportamiento del robot.

La static readiness fue reforzada para comprobar localmente flags reales
fail-closed, el adaptador `action_state` firmado gestionado y
scan-first/percepcion. Su efecto es `none`: no configura ni publica movimiento
y no puede otorgar `physical_motion_allowed`. Una salida `WARN` o `FAIL` por
observabilidad ausente conserva el perfil no actuante; tampoco un resultado
local satisfactorio sustituiria los gates presenciales.

La calibracion de completion fisica sigue pendiente. Su flujo canonico es
`tools/go2_physical_completion_calibration.py prepare`, `sign` y `verify`, con
los entornos privados `TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH`,
`TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE` y
`TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH`. La plantilla versionada
no autoriza movimiento.

`V2 05 PARADA SOFTWARE` y `./scripts/tfg_emergency_stop.sh` solicitan el abort
logico y el frenado software disponible. `V2 20 Go2 Lab STOP` detiene la sesion
de laboratorio. Ninguno es un E-stop fisico homologado: la parada fisica/vendor
debe estar accesible, identificada y validada presencialmente antes de una fase
actuante.

## Siguiente objetivo: sesion presencial

Estos comandos no habilitan movimiento; detenerse ante cualquier fallo y dejar
la sesion en `HARDWARE_SAFE_LAB`:

```bash
cd "$(git rev-parse --show-toplevel)"
export TFG_GO2_INTERFACE=<interfaz-ethernet-del-go2>
export TFG_GO2_GATE_SESSION="go2-lab-$(date +%Y%m%d)"
export TFG_GO2_GATE_OPERATOR="$USER"

./scripts/go2_lab_day.sh offline-release
./scripts/go2_lab_day.sh gates-init
# Registrar PASS solo tras observar evidencia presencial real para los gates;
# no usar placeholders como evidencia.
./scripts/go2_lab_gate_evidence.sh record --session "$TFG_GO2_GATE_SESSION" \
  --gate vendor_control_contract_reviewed --status PASS \
  --operator "$TFG_GO2_GATE_OPERATOR" \
  --evidence <ruta-privada> --note <nota>
./scripts/go2_lab_day.sh gates-report
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/$TFG_GO2_GATE_SESSION/report_latest.json"
./scripts/go2_lab_day.sh review
./scripts/go2_lab_day.sh session --interface "$TFG_GO2_INTERFACE" --backend whisper
```

La sesion presencial debe primero observar DDS/topics/sensores, identificar
firmware y command-set, validar parada fisica y registrar rosbag. Despues
requiere dataset YOLO real, calibracion, `CameraInfo`, TF, sincronizacion y
geofence medido antes de considerar micro-movimiento.

Para una comprobacion sin abrir sesion:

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

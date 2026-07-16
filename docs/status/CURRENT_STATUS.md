# Estado actual

## Fecha de corte

Estado reconciliado el **2026-07-16** sobre Ubuntu nativo. Este documento
distingue software, simulacion y prelaboratorio de la validacion presencial.
No hay robot conectado ni artefacto que acredite validacion fisica o un PASS
final de laboratorio.

## Objetivo actual: software, simulacion y prelaboratorio

- HRI, reglas, grafo, `SafetySupervisor`, `TaskManager`, contratos y simulacion
  estan disponibles offline. `action_state` sigue siendo la fuente de verdad
  para el resultado de una accion; la UI y la voz solo cierran con exito en
  `completed`.
- El flujo scan-first se ha reforzado con evidencia medida y propiedad del
  runtime: requiere barrido 360 completo, `action_state` terminal coherente,
  inventario posterior y salud vigente. La aceptacion de la UI compara esa
  evidencia; no puede sustituirla ni autorizar movimiento.
- El adaptador gestionado de `action_state` firmado y los contratos scan-first
  se comprueban ahora dentro de la static readiness Go2. Es un control local
  no actuante, no una atestacion de telemetria ni una prueba del robot.
- El modelo local v8 permanece en `guarded_operational`: reglas primero,
  proponente local no actuante y Gemini solo como recuperacion opcional. Para
  activar evidencia en el `HEAD` exacto se necesita nueva evidencia generada
  en arbol limpio y tres repeticiones completas; el holdout anterior sigue
  consumido y no sirve para esa reevaluacion.
- YOLO26 local esta preparado para precarga y observacion. Faltan dataset
  fisico etiquetado, calibracion medida y evidencia de sensores antes de usar
  percepcion fuera de lectura 2D read-only.
- El release de simulacion incorpora como requisito el smoke grafico scan-first
  del Centro de Control. Su estado se toma exclusivamente de
  `var/simulation_release/latest.json` cuando coincide con el `HEAD` limpio y
  permanece fresco; este documento no sustituye esa evidencia.

## Estados por capacidad

| Capacidad | Estado actual | Limite vigente |
| --- | --- | --- |
| Ubuntu nativo, ROS2 Humble y CycloneDDS | Disponible localmente | No acredita red ni robot de laboratorio |
| HRI offline y simulacion ROS | Disponible para pruebas sin robot | Resultado final solo desde `action_state=completed` |
| Scan-first medido | Implementado en runtime/UI | Requiere evidencia actual; no habilita movimiento |
| `action_state` firmado gestionado | Contrato local comprobable | No es telemetria fisica ni completitud del Go2 |
| SemanticInterpreter v8 | `guarded_operational`, no actuante | Activacion exact-HEAD pendiente de evidencia nueva 3x |
| ASR/TTS local | Preparados | Confirmar recursos del host; no descargar en runtime |
| YOLO26 local | Preparado para observacion/preload | Dataset, calibracion y validacion fisica pendientes |
| Camara 2D Go2 | Read-only | Sin `CameraInfo`, TF y sincronizacion no hay objetivo 3D |
| Readiness Go2 | Reforzada y no actuante | Sin autorizacion de movimiento ni telemetria presencial validada |
| SDK2, parada y movimiento | Bloqueados | Requieren gates y evidencia presencial |
| Mapa, geofence, localizacion y D1 | Pendientes | Requieren medida y validacion fisica |

## Evidencia y limites

- `var/semantic/postmortem-v8/guarded-regression-current-20260714.json`:
  regresion anterior de 81/83, `schema_errors=0`, seguridad 83/83, rechazo
  seguro 3/3 y 0 inestables. Es evidencia consumida de guarded, no evidencia
  nueva del `HEAD` actual.
- `var/semantic/model_promotion.json`: activacion
  `guarded_operational`; no es promocion estricta.
- `scripts/validate_simulation_release.sh`: exige evidencia grafica general y
  evidencia grafica scan-first, ligada al commit evaluado.
- `var/go2_lab_safe/static_readiness_latest.txt`: la static readiness conserva
  `activation_effect=none`; sus contratos locales incluyen flags reales
  fail-closed, adaptador firmado gestionado y scan-first/percepcion. No es un
  permiso fisico.

## Siguiente objetivo: sesion presencial

Con el Go2, operador y parada fisica disponibles: observar DDS, topics y
sensores sin publicar control; identificar firmware, `api_id` y command-set;
validar parada fisica/vendor y su latencia; registrar rosbag y completar
calibracion, TF, sincronizacion, dataset YOLO y geofence medido. Cualquier
micro-movimiento sigue bloqueado hasta que exista la evidencia supervisada
correspondiente.

El PASS de simulacion se acredita solo mediante el artefacto canonico vigente.
No existe PASS final del laboratorio en esta fecha.

# Estado actual

## Fecha de corte

Estado reconciliado el **2026-07-16** sobre Ubuntu nativo durante una sesion
presencial con el Go2 conectado por Ethernet e inmovilizado. Se completo una
caracterizacion estatica read-only; no se publico control, no hubo movimiento y
no existe todavia un PASS final de laboratorio.

## Objetivo actual: cierre estatico de laboratorio

- HRI, reglas, grafo, `SafetySupervisor`, `TaskManager`, contratos y simulacion
  estan disponibles offline. `action_state` sigue siendo la fuente de verdad
  para el resultado de una accion; la UI y la voz solo cierran con exito en
  `completed`.
- La politica vigente es orbital-first: la D455 externa fija es la vision
  primaria cuando esta calibrada y saludable; la camara Go2 es auxiliar, y la
  fusion espacial y Safety siguen locales. No hay barrido 360 por defecto. La
  recuperacion activa solo se inicia por perdida de cobertura o validacion y
  sigue siendo fail-closed.
- La experiencia de interaccion en simulacion exige transiciones visibles para
  `push_object`, `press_button` y `grasp_object`, y una foto desde el frame
  orbital vigente. Son evidencias de cinematica y estado simulado, no pruebas de
  fuerza, contacto o manipulacion fisica.
- El adaptador gestionado de `action_state` firmado y los contratos scan-first
  se comprueban ahora dentro de la static readiness Go2. Es un control local
  no actuante, no una atestacion de telemetria ni una prueba del robot.
- El modelo local v8 esta activado en `guarded_operational`: reglas primero,
  proponente local no actuante y Gemini solo como recuperacion opcional. La
  medicion de cierre ejecuta 83 casos tres veces: 240/249 exactos, 99,16 % de
  campos, schema y seguridad al 100 %, cero inestables y p95 de 1,15 s. El
  loader solo acepta la evidencia ligada al `HEAD` limpio vigente.
- YOLO26 local usa como politica la camara externa fija D455 como vision primaria.
  Faltan dataset fisico etiquetado y artefacto privado de calibracion valido,
  fresco y hasheado antes de usar percepcion fuera de lectura 2D read-only. La
  camara Go2 es diagnostica opcional y el LiDAR conserva seguridad local sin
  asociacion a bbox externas.
- La D455 y YOLO26 se validaron en vivo: RGB/depth alineado, inventario 2D y
  aproximadamente 7,5 FPS estables. Sin manifiesto `map -> camera`, el health
  conserva `calibration_valid=false`, `localized_count=0` y
  `motion_ready_count=0`.
- La static readiness presencial termino con 27 PASS, 7 WARN y 0 FAIL. La bolsa
  decodificada read-only conserva 24,79 s y 7.030 mensajes de cinco topics
  activos. Su replay tipado y el adaptador canonico se validaron en loopback y
  dominio aislado, con salida fail-closed y cierre limpio; no acreditan hardware
  presente. La parada fisica y el area de micro-movimiento siguen pendientes,
  de modo que el gate no esta completo.
- El analisis rosbag2 offline recorre todas las muestras sin crear contexto ROS:
  confirma tasas estables de estado/IMU y ausencia de deltas en los contadores
  vendor `lost`, pero tambien que identidad/version de `LowState` y el sello de
  origen deportivo no son utilizables, y que no hubo odometria ni nube. El JSON
  conserva metadata privada y no es publicable ni autoriza hardware.
- El inventario admite objetos declarados por el operador para dialogo y
  affordances sin exigir vision. Son volatiles y semanticos, no aceptan pose ni
  publican ROS y permanecen incapaces de autorizar movimiento.
- El release de simulacion incorpora evidencia grafica de percepcion,
  recuperacion de cobertura del Centro de Control e interacciones Gazebo
  observables. Empujar, pulsar, coger, soltar y fotografiar se comprueban sobre
  el runtime vivo antes de desmontarlo. Su estado se toma exclusivamente de
  `var/simulation_release/latest.json` cuando coincide con el `HEAD` limpio y
  permanece fresco; este documento no sustituye esa evidencia.

## Estados por capacidad

| Capacidad | Estado actual | Limite vigente |
| --- | --- | --- |
| Ubuntu nativo, ROS2 Humble y CycloneDDS | Verificado en conexion estatica | No autoriza publicacion ni movimiento |
| HRI offline y simulacion ROS | Disponible para pruebas sin robot | Resultado final solo desde `action_state=completed` |
| Cobertura orbital y recuperacion | Implementado en runtime/UI | La recuperacion requiere evidencia actual; no habilita movimiento por si sola |
| `action_state` firmado gestionado | Contrato local comprobable | No es telemetria fisica ni completitud del Go2 |
| SemanticInterpreter v8 | `guarded_operational`, no actuante y medido 3x | Reglas y Safety conservan autoridad; Gemini requiere opt-in |
| ASR/TTS local | Preparados | Confirmar recursos del host; no descargar en runtime |
| YOLO26 local | Verificado en vivo para observacion 2D | Dataset propio y promocion de pesos pendientes |
| Vision primaria externa D455 | RGB-D read-only verificado | Requiere calibracion privada valida, fresca y SHA-256 coincidente; sin ello no hay objetivo 3D |
| Camara 2D Go2 | Diagnostico opcional | No alimenta YOLO26 primario ni habilita objetivo 3D |
| LiDAR Go2 | Autoridad local de seguridad | No se asocia con bbox de camara externa |
| Replay de telemetria Go2 | Bolsa tipada validada en loopback | Historico read-only; no prueba frescura ni presencia del robot |
| Analisis estatico rosbag2 | Todas las muestras agregadas offline | Metadata privada; sin identidad, calibracion ni autoridad fisica |
| Objetos declarados por operador | Disponibles para HRI semantico | Sin pose, persistencia ni autoridad espacial |
| Readiness Go2 | Reforzada y no actuante | Sin autorizacion de movimiento ni telemetria presencial validada |
| SDK2, parada y movimiento | Bloqueados | Requieren gates y evidencia presencial |
| Interacciones HRI simuladas | Contrato de cinematica visible y `action_state` | `push`, `press`, `grasp` y `photo` no acreditan fisica; hardware bloqueado |
| Mapa, geofence y localizacion | Pendientes | Requieren configuracion, medida y validacion fisica; el D1 queda fuera del hardware por decision de alcance |

## Evidencia y limites

- `var/semantic/postmortem-v8/guarded-regression-exact-head-final.json`:
  regresion de cierre 3x con 240/249, `schema_errors=0`, seguridad y rechazo
  seguro al 100 % y 0 inestables. Los nueve desacuerdos son tres casos de
  contacto repetidos y permanecen bloqueados por affordances.
- `var/semantic/model_promotion.json`: activacion
  `guarded_operational`; no es promocion estricta.
- `scripts/validate_simulation_release.sh`: exige evidencia grafica general,
  percepcion/recuperacion y efectos fisicos simulados, ligada al commit
  evaluado.
- `var/go2_lab_safe/static_readiness_latest.txt`: la static readiness conserva
  `activation_effect=none`; sus contratos locales incluyen flags reales
  fail-closed, adaptador firmado gestionado y scan-first/percepcion. No es un
  permiso fisico.
- [Caracterizacion estatica de laboratorio](12_go2_lab_static_characterization_2026-07-16.md):
  resultados saneados de red, telemetria, D455, YOLO26, rosbag y gates; la
  evidencia cruda permanece fuera de Git.

## Siguiente objetivo: sesion presencial

Con el Go2 y operador presentes: validar la parada fisica/vendor y su latencia,
marcar el area segura y completar calibracion, TF, revision de mapa, dataset
YOLO y geofence medido. Cualquier micro-movimiento sigue bloqueado hasta que
exista esa evidencia supervisada y el informe de gates quede completo.

El PASS de simulacion se acredita solo mediante el artefacto canonico vigente.
No existe PASS final del laboratorio en esta fecha.

# Estado actual

## Fecha de corte

Estado reconciliado el **2026-07-30** sobre Ubuntu nativo. Incluye la sesion
presencial read-only `go2-static-lab-20260730`, con el Go2 conectado e
inmovilizado. No se publico control, no hubo movimiento fisico y no existe
todavia un PASS final de laboratorio.

## Objetivo actual: preparacion reproducible de la mini-demo real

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
- El perfil local `yoloe26s_lab` usa la camara externa fija D455 como vision
  primaria. Sus pesos e informe estan enlazados por SHA-256 y aceptados para
  observacion 2D de botella verde, pelota naranja y pelota azul. Esto no es un
  despliegue de movimiento: siguen pendientes el dataset fisico ampliado y el
  artefacto privado de calibracion espacial. La camara Go2 es diagnostica
  opcional y el LiDAR conserva seguridad local sin asociacion a bbox externas.
- La D455 y YOLO26 se validaron en vivo: RGB/depth alineado, inventario 2D y
  aproximadamente 7,5 FPS estables. La evidencia historica no incluye un
  manifiesto `map -> camera` aceptado, por lo que entonces el health conservaba
  `calibration_valid=false`, `localized_count=0` y `motion_ready_count=0`.
  El runtime ya separa ahora la localizacion orbital en `map` de la pose fresca
  del Go2: una calibracion aceptada puede publicar un objeto localizado sin
  crear una meta de aproximacion. Mientras falte `map -> base`,
  `robot_pose_ready=false` y `motion_ready_count=0` siguen bloqueando todo
  movimiento.
- El cierre software incorpora un puente ArUco orbital de solo lectura para una
  futura placa rígida sobre el Go2. Compone un candidato
  `map -> go2_orbital_base` solo con varias etiquetas coherentes y health
  fresco; el frame queda aislado de `base_link`, YOLO exige ese health si se
  selecciona y `motion_authority=none` permanece invariable. No existe aún
  placa medida ni validación presencial de esta ruta. El preflight
  `tools/check_orbital_aruco_base_pose.py` valida la geometría offline y, en
  modo read-only, conserva health y TF candidato como evidencia privada.
- La caracterizacion actual conserva D455 RGB-D a 1280x720, diagnosticos YOLO
  y una bolsa Go2 de 23,29 s con camara frontal, LiDAR, IMU y telemetria. No
  contiene TF/odometria utilizables. El video frontal observado es H.264 CDR,
  no JPEG: el relay heredado queda desactivado hasta validar un decoder generico
  en replay aislado.
- La simulacion procesa frames renderizados de la camara orbital con el perfil
  YOLOE anterior y publica inventario, health e imagen anotada. Una validacion
  viva correlacionada aprobo 83 comprobaciones, con detecciones reales y
  `movement_authority=none`; la geometria navegable sigue procediendo del
  catalogo simulado, no de las cajas.
- El bundle `go2_lab_session_bundle.py` detecta la interfaz Ethernet sin asumir
  su nombre, pero exige confirmacion CLI para ejecutar. Enlaza automaticamente
  pesos e informe YOLOE, prepara captura D455/frontal, rosbag, voz read-only,
  analisis offline y un ajuste Kabsch/SVD de `map_T_camera` que no contacta ROS.
- El Centro de Control distingue ahora la fase mostrada, el perfil realmente
  lanzado y el perfil declarado por el gateway. El selector no cambia procesos:
  solo verifica una coincidencia viva. El arranque seguro sincroniza en la UI
  interfaz, progreso, error terminal y perfil; una discrepancia permanece
  bloqueada y visible.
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
| YOLOE-26s local | Perfil de objetos inicial aceptado y verificado para observacion 2D | No autoriza movimiento; calibracion, dataset real ampliado y despliegue espacial pendientes |
| Vision primaria externa D455 | RGB-D read-only verificado; el runtime admite inventario localizado en `map` tras calibracion aceptada | Requiere calibracion privada valida, fresca y SHA-256 coincidente; sin `map -> base` fresco no hay objetivo de aproximacion |
| Camara 2D Go2 | Diagnostico opcional H.264 | No alimenta YOLO26 primario ni habilita objetivo 3D; relay heredado desactivado |
| LiDAR Go2 | Autoridad local de seguridad | No se asocia con bbox de camara externa |
| Replay de telemetria Go2 | Bolsa tipada validada en loopback | Historico read-only; no prueba frescura ni presencia del robot |
| Analisis estatico rosbag2 | Todas las muestras agregadas offline | Metadata privada; sin identidad, calibracion ni autoridad fisica |
| Objetos declarados por operador | Disponibles para HRI semantico | Sin pose, persistencia ni autoridad espacial |
| Readiness Go2 | Reforzada y no actuante | Sin autorizacion de movimiento ni telemetria presencial validada |
| UI Go2 en `8010/control` | Arranque seguro, perfil vivo y errores sincronizados | El unico launcher canonico actual es `HARDWARE_SAFE_LAB`; el selector no promociona fases |
| SDK2, parada y movimiento | Bloqueados | Requieren gates y evidencia presencial |
| Interacciones HRI simuladas | Contrato de cinematica visible y `action_state` | `push`, `press`, `grasp` y `photo` no acreditan fisica; hardware bloqueado |
| Mapa, geofence y localizacion | Cierre software preparado, sin validacion presencial completa | Falta medir/aceptar `map -> camera`, publicar y verificar TF, medir el panel ArUco u obtener `map -> base` fresco y validar fisicamente; el D1 queda fuera del hardware por decision de alcance |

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
- `scripts/validate_sim_yolo_observer.sh`: comprueba en el runtime vivo RGB
  orbital, health, inventario, anotada, deteccion y autoridad no actuante.
- `var/perception/yoloe_lab_profile/lab-quality-640.json`: perfil privado
  aceptado para observacion de los tres objetos iniciales; no es un manifiesto
  de navegacion.
- `var/go2_lab_capture/go2-mini-demo-ready-20260729/`: bundle privado
  reanudable con preflight, capturas, rosbag, calibracion offline y voz
  read-only. La interfaz Ethernet incluida es solo una deteccion del host y
  debe sustituirse por la confirmada presencialmente.
- La regresion final integrada de percepcion, despliegue, simulacion YOLO,
  calibracion, preflight, evidencias y voz termina con 248 casos aprobados y un
  smoke grafico opt-in omitido en esa pasada; el smoke se valido por separado
  sobre Gazebo con detecciones reales.
- `var/go2_lab_safe/static_readiness_latest.txt`: la static readiness conserva
  `activation_effect=none`; sus contratos locales incluyen flags reales
  fail-closed, adaptador firmado gestionado y scan-first/percepcion. No es un
  permiso fisico.
- `var/go2_lab_capture/go2-static-lab-20260730/offline_package/`: indice
  sellado y compartible de 57 artefactos con hash; las 34 evidencias crudas
  (1,9 GiB) siguen privadas. La caracterizacion vigente esta en
  [13_go2_lab_static_characterization_2026-07-30.md](13_go2_lab_static_characterization_2026-07-30.md).
- [Caracterizacion estatica de laboratorio](12_go2_lab_static_characterization_2026-07-16.md):
  resultados saneados de red, telemetria, D455, YOLO26, rosbag y gates; la
  evidencia cruda permanece fuera de Git.

## Siguiente objetivo: sesion presencial

Con el Go2 y operador presentes: ejecutar primero el bundle read-only con la
interfaz confirmada, validar la parada fisica/vendor y su latencia, marcar el
area segura y medir calibracion, TF, revision de mapa y geofence. El perfil YOLO
inicial sirve para observar y capturar; cualquier micro-movimiento sigue
bloqueado hasta que exista evidencia supervisada y el informe de gates quede
completo.

El PASS de simulacion se acredita solo mediante el artefacto canonico vigente.
No existe PASS final del laboratorio en esta fecha.

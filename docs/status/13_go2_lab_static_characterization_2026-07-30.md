# Caracterizacion estatica Go2 en laboratorio - 2026-07-30

## Alcance y veredicto provisional

Este informe recoge una sesion presencial de observacion del Go2 y del
laboratorio. El robot permanecio en `locking posture L2+A`, en reposo, sin
levantarse y sin ejecutar movimiento. No se publicaron comandos de control ni
se habilitaron navegacion, brazo D1 o acciones por voz.

El resultado se mantiene **pendiente de validacion**. No se declara `PASS` de
hardware, calibracion, localizacion, movimiento ni preparacion para acciones
fisicas. La evidencia sirve para continuar el desarrollo offline y para
preparar una futura sesion actuante con gates presenciales.

## Actualizacion read-only `observation-004`

La revision reproducible `observation-004` cerro la caracterizacion pasiva sin
activar control: el grafo ROS del Go2, RGB/D455, profundidad alineada,
`CameraInfo`, detecciones YOLO, imagen anotada y health fueron observados y
guardados. El informe mantiene correctamente `relative_micro_movement` y
`object_navigation` en `BLOCKED`.

La bolsa Go2 de 23,29 s contiene 662 mensajes de camara frontal, 340 nubes
LiDAR, 5.818 IMU, 116 estados LiDAR y telemetria Unitree. El analisis confirma
reposo durante la captura y no encontro odometria, pose, `/tf` ni `/tf_static`
utilizables. Por ello no se puede derivar una pose `map -> base` ni una meta
fisica a partir de esta evidencia.

La camara frontal se conserva como flujo H.264 extraido offline desde
`/frontvideostream`; no se expone como `sensor_msgs/Image` en el dominio del
robot. La D455 orbital entrega RGB, profundidad alineada y `CameraInfo` cerca
de 15 Hz. La imagen anotada actual confirma observacion 2D de las pelotas; la
botella no se considero localizada ni se promociono a objetivo si no aparecia
en esa toma. Cualquier persona u objeto incidental visible sigue siendo
evidencia privada, nunca un objetivo HRI por defecto.

## Hechos de la sesion

- El area azul observable del laboratorio se midio como **2,75 m de ancho por
  2,00 m de profundidad**, en la orientacion actual de la camara orbital y del
  robot.
- La botella verde del laboratorio tiene una altura aproximada de **0,30 m**.
- La **Intel RealSense D455 orbital** es la fuente visual primaria prevista para
  el inventario global del laboratorio.
- La camara RGB frontal del Go2 queda como fuente auxiliar y diagnostica. No se
  promueve a fuente primaria ni autoriza objetivos espaciales.
- El LiDAR y la telemetria del Go2 conservan sus limites de seguridad locales;
  una deteccion visual no sustituye a la validacion espacial ni a los gates de
  movimiento.
- La evidencia YOLO corresponde a observacion 2D diagnostica. YOLO no tiene
  autoridad para publicar metas, mover el robot ni aprobar acciones.

## Evidencia privada disponible

Los ficheros completos permanecen bajo `var/`, fuera del material versionable.
Las referencias siguientes no contienen credenciales ni identificadores
privados:

```text
var/go2_lab_capture/go2-static-lab-20260730/manifest.json
var/go2_lab_capture/go2-static-lab-20260730/orbital/orbital-rgb.png
var/go2_lab_capture/go2-static-lab-20260730/orbital/orbital-rgb.json
var/go2_lab_capture/go2-static-lab-20260730/orbital/yolo-annotated.png
var/go2_lab_capture/go2-static-lab-20260730/orbital/yolo-annotated.json
var/go2_lab_capture/go2-static-lab-20260730/orbital/rgbd-perception/
var/go2_lab_capture/go2-static-lab-20260730/orbital/rgbd-yolo-observation-004/
var/go2_lab_capture/go2-static-lab-20260730/orbital/orbital-rgb-observation-004.png
var/go2_lab_capture/go2-static-lab-20260730/orbital/yolo-annotated-observation-004.png
var/go2_lab_capture/go2-static-lab-20260730/front/go2-front-720-observation-004.*
var/rosbags/20260730-145324-go2-static-lab-20260730-observation-004/
var/go2_lab_capture/go2-static-lab-20260730/telemetry/go2-observability-analysis-observation-004.json
var/go2_lab_capture/go2-static-lab-20260730/preflight/observation-004/
var/go2_lab_capture/go2-static-lab-20260730/telemetry/
var/go2_lab_capture/go2-static-lab-20260730/preflight/
var/go2_lab_capture/go2-static-lab-20260730/metadata/
```

La captura RGB orbital es de 1280x720 y conserva `CameraInfo`, profundidad
alineada y diagnosticos en la bolsa RGB-D. Los manifiestos registran acceso de
solo suscripcion, sin publicaciones, llamadas de servicio ni RPC de control.
La bolsa RGB-D es una evidencia acotada de observacion, no una calibracion ni
un mapa navegable.

La evidencia visual muestra el rectangulo azul, el Go2 en reposo, una pelota
azul, una pelota naranja, una botella verde y otros elementos del laboratorio.
La presencia visual en una imagen no implica que el objeto este localizado en
el marco `map`, sea navegable o este validado para una accion.

Tambien se conservo un snapshot local de los contratos Unitree que ya estaban
instalados en el host: mensajes ROS, IDL DDS y manifiestos de `unitree_go`.
No se intento copiar el sistema de ficheros del robot ni software de terceros:
la sesion no acreditaba acceso read-only autenticado a esa parte del equipo y
los contratos expuestos por ROS son la evidencia reproducible pertinente para
continuar el desarrollo offline.

La bolsa observada de `/frontvideostream` aporta un hallazgo de compatibilidad:
su wire payload contiene H.264 con selector de calidad, mientras que el relay
local existente fue escrito contra el IDL de tres arrays JPEG. Por tanto, el
relay no se considera una fuente RGB funcional del Go2. La extracción H.264
offline queda validada; un adaptador futuro debe suscribirse en lectura,
decodificar el contrato observado y publicar una imagen solo diagnostica, sin
otorgar TF ni autoridad de movimiento.

## Percepcion y YOLO

La cadena actualmente documentada es:

```text
D455 orbital RGB/RGB-D
        -> YOLO local
        -> detecciones 2D e imagen anotada
        -> inventario diagnostico
```

Las detecciones permanecen con `localized=false`, `validated=false` y sin
`motion_target_ready`. La profundidad alineada permite continuar la auditoria,
pero no demuestra por si sola la transformacion camara-mapa. Antes de usar una
deteccion para movimiento faltan, como minimo, calibracion extrinseca medida,
TF fresco, sincronizacion, error espacial cuantificado, revision del mapa y
geofence validado.

La camara frontal del Go2 se capturo mediante suscripcion read-only al topic
vendor `/frontvideostream` y se extrajo offline. No se inicio un bridge nuevo
ni se supone que exista un topic RGB convencional.

## Zona azul y catalogo inicial

La medicion del usuario se conserva como **borrador metrico**, no como
geofence operativo. La convencion de trabajo para el futuro documento de
calibracion es:

```text
esquina frontal izquierda -> (0.00, 0.00) m
esquina frontal derecha   -> (2.75, 0.00) m
esquina trasera derecha    -> (2.75, 2.00) m
esquina trasera izquierda  -> (0.00, 2.00) m
```

Esta convencion requiere confirmacion de orientacion, puntos de referencia y
error de medida antes de producir un `map_T_camera` o autorizar navegacion. La
botella verde se registra con altura aproximada de 0,30 m; su pose, base y
distancia no se declaran calibradas en este informe.

El catalogo de objetos de la sesion debe permanecer descriptivo: pelota azul,
pelota naranja y botella verde. Los objetos decorativos, personas y otros
elementos visibles no se convierten automaticamente en objetivos del robot.

## Preflight y limites actuales

El bundle de sesion registra `activation_effect=none`, movimiento real
deshabilitado, brazo real deshabilitado, ausencia de publishers de ROS y
ausencia de bridge de comandos. Esos son controles de seguridad y no un PASS
de hardware.

El preflight historico `observation-004` sustituyo la ejecucion antigua de
instrumentacion: confirmo robot graph, D455 RGB/profundidad/`CameraInfo`, YOLO
diagnostico y ausencia de bridge de mando. Su veredicto global queda
conservado como `BLOCKED`: faltan calibracion aceptada, TF,
odometria/localizacion, geofence fisico validado y parada vendor/fisica
verificada. Ese bloqueo es el resultado correcto para esta fase y no implica
un fallo de hardware.

El auditor de readiness estatico se ha acotado para la proxima sesion:
unicamente consulta en modo lectura, sin abrir reglas de red ni ejecutar
probes, y un timeout suyo queda como `PENDING` diagnostico. Ese timeout no
bloquea por si solo una observacion cuando los grafos robot y orbital se han
comprobado por separado. No modifica los veredictos de movimiento relativo ni
navegacion, que permanecen siempre `BLOCKED` en esta herramienta.

La UI de Centro de Control ahora muestra al lado del microfono el motivo real
por el que no puede grabar (gateway no disponible, transicion, HRI ocupado o
bloqueado). Es un diagnostico de disponibilidad; no inicia el gateway ni
habilita acciones de hardware.

Por tanto, quedan sin cerrar:

1. ejecucion presencial del preflight read-only corregido y compatible con la
   version instalada de ROS 2;
2. prueba presencial de microfono, ASR y TTS en el perfil `HARDWARE_SAFE_LAB`;
   la UI ya expone indisponibilidades, pero no acredita el audio real por si
   misma;
3. identificacion y salud fresca del robot, sin exponer seriales en este
   documento;
4. parada fisica/vendor localizada y validada presencialmente;
5. calibracion D455 a un mapa real con correspondencias medidas;
6. TF, odometria, pose y LiDAR suficientes para una futura localizacion;
7. geofence basado en el recinto azul, con margen interior conservador;
8. validacion de detecciones de botella y pelotas en condiciones del
   laboratorio;
9. prueba actuante independiente, autorizada y posterior a este informe.

## Continuacion offline

El trabajo puede continuar sin el robot usando la evidencia privada y los
artefactos locales:

```bash
cd /home/tfgold/TFG/TFG
./scripts/analyze_go2_offline_capture.sh \
  var/go2_lab_capture/go2-static-lab-20260730/orbital/rgbd-perception \
  --output var/go2_lab_capture/go2-static-lab-20260730/rosbag/observability-analysis.json
./scripts/replay_go2_observability_offline.sh --dry-run
```

El replay debe ejecutarse en un dominio aislado y solo para desarrollar
consumidores, UI, inventario y auditorias. No equivale a presencia del robot,
calibracion, frescura ni permiso de movimiento.

El siguiente paquete offline debe conservar:

- el manifiesto de sesion y hashes privados;
- la bolsa RGB-D y las imagenes anotadas;
- el modelo YOLO local y su informe de calidad, sin duplicar pesos si ya estan
  disponibles en `.deps`;
- la version del repositorio y los locks de dependencias;
- una plantilla de correspondencias de calibracion sin valores inventados;
- pruebas de contrato para `localized`, `validated` y
  `motion_target_ready`;
- y este informe junto con el estado prelaboratorio y la caracterizacion del
  2026-07-16.

## Siguiente sesion presencial

La secuencia recomendada es estrictamente incremental:

1. Confirmar postura de reposo, parada fisica y zona despejada.
2. Ejecutar el preflight corregido en modo read-only.
3. Capturar telemetria, RGB, profundidad, CameraInfo, TF y diagnosticos con
   timestamps frescos.
4. Confirmar que la D455 esta fija y que la zona azul no ha cambiado.
5. Medir correspondencias y calcular la calibracion offline, sin publicarla.
6. Revisar el mapa, margenes y objetos antes de crear cualquier objetivo.
7. Repetir YOLO y comparar presencia, frescura y falsos positivos.
8. Registrar un veredicto separado para observacion, localizacion y
   movimiento.
9. Solo despues de cerrar los gates presenciales, definir un micro-test
   actuante independiente, con parada fisica disponible y grabacion completa.

Hasta entonces, las ordenes de voz, la UI, YOLO y el inventario deben seguir en
modo informativo. El brazo D1 permanece exclusivamente simulado y no se
conecta al Go2 real.

## Referencias internas

- [12_go2_lab_static_characterization_2026-07-16.md](12_go2_lab_static_characterization_2026-07-16.md)
- [11_pre_laboratory_state_2026-07-14.md](11_pre_laboratory_state_2026-07-14.md)
- [README.md](README.md)
- Evidencia privada: `var/go2_lab_capture/go2-static-lab-20260730/`

# Caracterizacion estatica Go2 en laboratorio

Fecha de sesion: **2026-07-16**. Esta evidencia corresponde a una conexion
Ethernet presencial con el Go2 inmovilizado. No se publico ningun comando de
control, no se ejecuto movimiento y no se escribio contenido persistente en el
robot.

Los identificadores de red, numeros de serie, capturas crudas y detalles de
hardware permanecen en `var/`, ignorados por Git. Este documento solo conserva
resultados tecnicos saneados y reproducibles.

## Resultado de la fase estatica

- CycloneDDS observo telemetria de estado del Go2, IMU y canales de
  observabilidad del LiDAR a bordo. El grafo anuncio topics de odometria, pero
  no entregaron muestras durante la ventana capturada.
- La readiness no actuante termino con **27 PASS, 7 WARN y 0 FAIL**. Los avisos
  corresponden a fuentes opcionales sin muestra durante la ventana, no a una
  autorizacion degradada.
- Se capturo una bolsa decodificable read-only de **24,79 s**, **7.030
  mensajes** y aproximadamente **3,1 MiB**. Contiene `LowState`,
  `SportModeState`, estado e IMU del LiDAR y `tf_static`; se cerro limpiamente y
  no dejo recorder activo.
- La bolsa paso el contrato de replay v6: 11 topics declarados, 5 con mensajes,
  ningun topic de control y ninguna capacidad para autorizar hardware. Los seis
  canales de pose, odometria, nube, mapas y rangos declarados con cero mensajes
  se consideran **inactivos durante esta ventana estatica**, no averiados.
- El gate de revision del contrato vendor, supervisor presente y rosbag activo
  dispone de evidencia. La parada fisica validada y el area de micro-movimiento
  marcada siguen `PENDING`; por ello el informe de gates esta incompleto.
- Todos los flags de movimiento, navegacion, brazo y publicacion supervisada
  permanecieron desactivados.

## Analisis offline completo de la captura

La captura decodificada `20260716-130322-go2-static-decoded` se analizo desde
almacenamiento rosbag2, sin inicializar `rclpy`, unirse al grafo DDS, abrir red
ni publicar. El informe tecnico privado se conserva en
`var/go2_lab_capture/static_observability_analysis_latest.json` y declara
`read_only=true`, `network_access=none`, `ros_graph_joined=false` y
`may_authorize_hardware=false`.

### Observaciones

- El contrato de la bolsa es `2026.07.go2-real-adapter-contract-v7`: 11 topics
  declarados, 5 activos y 7.030 mensajes en una ventana de aproximadamente
  24,7 s. Los topics activos fueron `/lf/lowstate`, `/lf/sportmodestate`,
  `/tf_static`, `/utlidar/imu` y `/utlidar/lidar_state`.
- No hubo topics de control. No hubo mensajes en
  `/utlidar/cloud_base`, `/utlidar/grid_map`, `/utlidar/height_map`,
  `/utlidar/range_info`, `/utlidar/robot_odom` ni `/utlidar/robot_pose`.
  Es una ausencia durante esta ventana, no un diagnostico de averia.
- `LowState` aporto 494 muestras a unos 20 Hz; sus ticks fueron estrictamente
  crecientes. La lista de version de identidad fue `[0, 0]`, el serial crudo no
  se incluyo y el informe marca la identidad como no utilizable.
- El mensaje contiene 20 slots de estado de motor y 16 aparecieron con el campo
  vendor `mode` distinto de cero. Esto no valida un recuento fisico de motores.
  Los contadores `lost` observados fueron constantes por indice durante la
  captura: la mayor parte en 0, con valores no cero en los indices 2, 5, 7, 13,
  14 y 15.
- `SportModeState` aporto 247 muestras a unos 10 Hz, con modo 5, tipo de marcha
  0, codigo de error 0 y todos los checks de estacionariedad dentro de los
  umbrales de esta captura. Su `source_stamp` fue `[0, 0]` en todas las
  muestras.
- El estado del LiDAR aporto 123 muestras a unos 5 Hz y el IMU del LiDAR 6.165
  muestras a unos 250 Hz. Los strings de version del propio LiDAR se observan
  como `1.2.3`, `1.0.0.38` y `1.0.9`; son campos observados de ese componente,
  no una identidad del robot ni una prueba de firmware del Go2.
- El `tf_static` observado solo contiene cuatro pares de frames de la camara
  orbital. No contiene `map` ni un frame base del Go2.

### Interpretacion y limites

La version/identidad `[0, 0]` y el serial omitido no identifican el robot ni su
firmware. Tampoco se debe inferir firmware del Go2 a partir de los strings de
version del LiDAR. Un contador `lost` constante, incluido un valor no cero, es
solo evidencia historica de un contador vendor: por si solo no prueba un fallo
actual, perdida de comunicacion ni su ausencia. Hace falta validar la semantica
vendor y una politica live de delta/timeout antes de diagnosticar.

El `source_stamp` cero no sirve para evaluar frescura. Los timestamps de la
bolsa describen el replay y permiten calcular su duracion, pero no sustituyen
un reloj o heartbeat fresco del robot. La estacionariedad calculada es una
propiedad de las muestras grabadas, no una afirmacion sobre el estado presente.
Los topics sin mensajes y los campos cero o constantes se reportan tal cual; no
se rellenan ni se reparan por inferencia.

El resultado es apto para inspeccion y replay aislado, nunca para autorizar
hardware o movimiento. La ausencia de odometria, pose y nube, junto con la
ausencia de un frame `map`, impide satisfacer los validadores estrictos de
movimiento. Cualquier prueba posterior debe repetir una ruta online con
telemetria fresca, identidad aprobada, parada fisica y todos los gates
presenciales cerrados.

## Vision primaria externa

La fuente visual principal es una Intel RealSense D455 fija y externa al Go2:

```text
/tfg/orbital/color/image_raw
/tfg/orbital/aligned_depth_to_color/image_raw
/tfg/orbital/color/camera_info
```

La camara frontal del Go2 queda limitada a fuente auxiliar y diagnostico opt-in.
La D455 orbital fija es la fuente visual primaria si se completa su calibracion y
health. El LiDAR del Go2 mantiene autoridad local de obstaculos y seguridad; sus
muestras no se asocian automaticamente con bbox de la camara orbital.

La cadena D455 -> YOLO26 -> inventario se valido en vivo:

- RGB y depth alineado se reciben con QoS `RELIABLE`, `VOLATILE`, depth 1;
- YOLO26 cargo en CUDA y alcanzo aproximadamente **7,5 FPS** en regimen estable;
- el inventario 2D publico detecciones y affordances sin coordenadas;
- `depth_valid=true`, pero `calibration_valid=false` y `tf_valid=false`;
- `localized_count=0` y `motion_ready_count=0`;
- el estado canonico fue `detecting_2d` y el motivo fue la ausencia de
  calibracion externa y TF medidos.

Este resultado es deliberadamente fail-closed: profundidad alineada no equivale
a conocer `map -> camera`. Sin extrinsecos, revision de mapa y error medido, una
deteccion solo puede informar o pedir aclaracion; nunca producir un goal.

## Evidencia privada

Los artefactos completos se conservan localmente bajo:

```text
var/go2_lab_capture/
var/go2_lab_safe/
var/rosbags/
```

Estas rutas estan ignoradas por Git. La evidencia incluye readiness, health,
inventario, logs de arranque, rosbag y el informe de gates. No debe copiarse a
documentacion publica sin saneamiento.

El cierre offline sello 868 ficheros (aproximadamente 329 MiB) en un manifiesto
SHA-256 privado. Esto permite detectar cambios accidentales en capturas, grafo,
PCAP, bolsa e informe sin volver a conectar el Go2.

## Replica offline reutilizable

La bolsa decodificada se puede validar y reproducir sin Ethernet, en loopback y
en un dominio ROS aislado:

```bash
./scripts/replay_go2_observability_offline.sh --dry-run
./scripts/replay_go2_observability_offline.sh --domain 231 --rate 1.0
```

El launcher elimina `CYCLONEDDS_URI`, fuerza `ROS_LOCALHOST_ONLY=1`, rechaza el
dominio 0 y cualquier flag de actuacion, verifica los tipos oficiales Unitree y
solo reproduce topics read-only con mensajes. En esta sesion se decodifico de
nuevo un `unitree_go/msg/LowState` desde otro proceso local, confirmando que la
captura sirve para desarrollar consumidores ROS 2 sin el robot. El replay nunca
equivale a presencia de hardware, calibracion ni permiso de movimiento.

El analisis offline completo de esa bolsa se repite con:

```bash
./scripts/analyze_go2_offline_capture.sh
```

Sin argumentos usa el puntero privado
`var/go2_lab_capture/static_decoded_bag_latest.txt` y actualiza el informe
privado anterior. Tambien admite una bolsa explicita y una salida alternativa:

```bash
./scripts/analyze_go2_offline_capture.sh /ruta/privada/captura \
  --output var/go2_lab_capture/analisis.json
```

El launcher exige que los flags de movimiento/publicacion esten desactivados,
carga solo los overlays locales de ROS 2 y Unitree, y delega la lectura al
analizador directo de rosbag2. Admite las parejas vendor `/lowstate` y
`/lf/lowstate`, y `/sportmodestate` y `/lf/sportmodestate`, conservando el
resumen por topic para poder compararlas. No consulta el robot ni usa red. La
ruta de la bolsa y cualquier serial permanecen fuera de este documento; el
informe omite
`LowState.sn`, pero conserva otros strings tecnicos sin sanear y declara
`public_safe=false`. Debe permanecer bajo `var/`. Si faltan los overlays o la
bolsa privada, el comando falla cerrado.

El adaptador canonico de telemetria tambien se ejecuto contra ese replay con
CycloneDDS. Recibio `LowState` y `SportModeState`, publico los topics canonicos
de salud, modo y estado, y mantuvo `authority_ready=false` y
`motion_safety_inputs_ready=false`: la bolsa no contiene odometria ni nube y las
muestras estaticas no satisfacen los validadores estrictos de movimiento. El
proceso termino limpiamente por `SIGINT`, sin publicar control ni dejar nodos
residuales.

El Centro de Control permite ademas declarar objetos observados por el operador
para ejercitar dialogo, referencias y affordances sin depender de vision. Estas
entradas son volatiles y semanticas: no aceptan pose, no publican ROS y siempre
mantienen `localized=false`, `validated=false` y
`motion_target_ready=false`.

## Bloqueos que permanecen

1. Validar presencialmente la ruta de parada fisica/vendor.
2. Marcar y medir el area segura para micro-movimiento.
3. Calibrar la D455 fija contra el mapa y congelar `CameraInfo`, resolucion,
   revision de mapa, TF, limites de error, frescura y SHA-256.
4. Capturar y revisar el dataset real de los objetos del laboratorio antes de
   promover pesos YOLO26 a un perfil con movimiento.
5. Construir o verificar mapa, localizacion, geofence y keepout reales.
6. Mantener el brazo D1 exclusivamente en simulacion; no instalarlo ni
   conectarlo al Go2 real. El bloqueo fail-closed de cualquier capacidad D1 en
   hardware es permanente dentro de este proyecto.
7. Ejecutar solo entonces un micro-movimiento supervisado con rosbag y parada
   fisica disponible.

Hasta cerrar esos puntos, el Centro de Control puede observar, interpretar voz,
mostrar inventario 2D y explicar bloqueos, pero no debe mover el robot ni
actuar con D1. La observacion orbital es estatica; solo procede un barrido LiDAR
explicito y acotado si se pierde cobertura o validacion horizontal.

# Caracterizacion estatica Go2 en laboratorio

Fecha de sesion: **2026-07-16**. Esta evidencia corresponde a una conexion
Ethernet presencial con el Go2 inmovilizado. No se publico ningun comando de
control, no se ejecuto movimiento y no se escribio contenido persistente en el
robot.

Los identificadores de red, numeros de serie, capturas crudas y detalles de
hardware permanecen en `var/`, ignorados por Git. Este documento solo conserva
resultados tecnicos saneados y reproducibles.

## Resultado de la fase estatica

- CycloneDDS observo telemetria de estado del Go2, IMU, odometria y los canales
  de observabilidad del LiDAR a bordo.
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

## Vision primaria externa

La fuente visual principal es una Intel RealSense D455 fija y externa al Go2:

```text
/tfg/orbital/color/image_raw
/tfg/orbital/aligned_depth_to_color/image_raw
/tfg/orbital/color/camera_info
```

La camara frontal del Go2 queda limitada a diagnostico opt-in. El LiDAR del Go2
mantiene autoridad local de obstaculos y seguridad; sus muestras no se asocian
con bbox de la camara orbital.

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
6. Ejecutar solo entonces un micro-movimiento supervisado con rosbag y parada
   fisica disponible.

Hasta cerrar esos puntos, el Centro de Control puede observar, interpretar voz,
mostrar inventario 2D y explicar bloqueos, pero no debe mover el robot.

# Cierre De Localizacion 3D Orbital Del Go2

## Proposito

Este procedimiento cierra el hueco entre la deteccion visual 2D de la D455
orbital y una observacion espacial util en el marco `map`. No habilita ni
publica movimiento. La autorizacion de movimiento sigue fuera de este documento
y requiere la presencia del operador, parada fisica, geocerca, supervisor,
planner y gates presenciales independientes.

La evidencia de partida es privada y corresponde a
`var/go2_lab_capture/go2-static-lab-20260730/`: D455 RGB-D con profundidad
alineada y `CameraInfo`, YOLO de observacion alrededor de 7,5 FPS, y telemetria
Go2 sin una cadena fresca `map -> odom -> base` durante el reposo. Por tanto, no
se debe inferir que una caja YOLO sea una meta navegable.

## Estados Que No Se Deben Confundir

```text
YOLO_2D_OBSERVED
  RGB + caja + clase + confianza
  sin coordenadas espaciales

MAP_LOCALIZED_NO_ROBOT_POSE
  RGB-D alineado + CameraInfo + map->camera calibrado y fresco
  objeto con x/y en map, pero robot_pose_ready=false
  no hay distancia relativa, bearing ni approach_goal

ORBITAL_BASE_POSE_CANDIDATE
  map->camera calibrado + panel ArUco rigido medido sobre el Go2
  varios marcadores visibles y consistentes publican map->go2_orbital_base
  health fresco con motion_authority=none
  sigue sin conceder navegacion, velocidad ni autoridad de movimiento

APPROACH_CANDIDATE
  MAP_LOCALIZED_NO_ROBOT_POSE + ORBITAL_BASE_POSE_CANDIDATE fresco
  YOLO configurado explicitamente para ese frame y health correlacionado
  distancia, bearing y pose de aproximacion calculadas
  sigue sin autoridad de movimiento

MOTION_AUTHORIZED
  APPROACH_CANDIDATE + geocerca + LiDAR/obstaculos + planner +
  SafetySupervisor + TaskManager + autorizacion humana presencial
```

`motion_target_ready` solo puede ser verdadero en el tercer estado y nunca se
deriva de la caja 2D, de una imagen frontal ni de una posicion declarada por el
operador. El inventario expone `robot_pose_ready`,
`approach_goal_ready` y los estados de health
`object_frame_tf_valid` / `robot_pose_tf_valid` para que esta diferencia sea
visible en la UI y en la evidencia.

## Roles De Sensores

| Fuente | Uso admitido | No autoriza por si sola |
| --- | --- | --- |
| D455 orbital | Contexto global, YOLO 2D, RGB-D alineado, `CameraInfo`, objeto en `map` despues de calibracion | Pose del Go2, ruta, goal o movimiento |
| LiDAR del Go2 | Obstaculo y geometria local para Safety | Clase, color o asociacion con una bbox orbital |
| Camara frontal Go2 | Foto/inspeccion y diagnostico a ras de robot | TF, profundidad calibrada u objetivo global |
| `map -> odom -> base` o `map -> go2_orbital_base` candidato | Posicion relativa del robot respecto al objeto cuando su origen, frescura y consistencia estan validados | Calibracion de la D455 o validez de YOLO |

El soporte orbital no es una referencia permanente. Cualquier cambio de altura,
angulo, zoom, soporte, orientacion, `CameraInfo` o revision del plano invalida
el manifiesto y obliga a repetir las mediciones.

## Preparacion Offline Ya Disponible

1. `tools/prepare_orbital_map_calibration.py` recibe correspondencias privadas,
   calcula el ajuste rigido Kabsch/SVD y genera informe con residuales. No
   contacta ROS ni autoriza movimiento.
2. Solo `--accept` con SHA-256 fijado puede escribir `enabled=true`; exige al
   menos seis correspondencias y todos los umbrales de ajuste.
3. `tools/publish_orbital_calibration_tf.py` consume un manifiesto ya aceptado
   y publica exclusivamente el TF estatico `map -> camera`. En `--dry-run`
   no requiere ROS y solo muestra la transformacion validada. El proceso no
   abre sockets del Go2, no crea clientes de comandos y no publica velocidad.
4. `perception_bridge` puede mantener el objeto localizado en `map` cuando la
   D455 esta calibrada aunque el Go2 siga en reposo; bloquea la aproximacion
   hasta recibir el TF fresco de la base.

Los manifiestos, correspondencias, hashes, fotos, rosbags y capturas quedan en
`var/` y no se incorporan a Git.

## Sesion Presencial Sin Movimiento

### 1. Fijar El Marco Y Las Referencias

1. Mantener el Go2 bloqueado y el boton/parada fisica disponible.
2. Fijar la D455 sin moverla durante la sesion y registrar soporte, altura,
   angulo, frame de camara y revision del plano.
3. Definir el origen, ejes y limite interior conservador del rectangulo azul.
   La medida aproximada de `2,75 m x 2,00 m` sirve para planificar, no para
   aceptar una geocerca definitiva.
4. Colocar al menos seis referencias con coordenadas tridimensionales medidas;
   deben cubrir el area y tener variacion de altura. Las cuatro esquinas de un
   rectangulo coplanar no bastan para estimar una transformacion 3D fiable.

### 2. Capturar Y Ajustar

Guardar las correspondencias privadas conforme al esquema
`tfg.perception.orbital_map_correspondences.v1`, incluyendo los puntos en el
frame de camara y en `map`. Primero ejecutar un ajuste que no escribe un
manifiesto habilitado:

```bash
cd /home/tfgold/TFG/TFG
.venv/bin/python tools/prepare_orbital_map_calibration.py \
  /ruta/privada/correspondencias.json \
  --output-manifest var/go2_lab_capture/orbital-map-calibration.json \
  --report var/go2_lab_capture/orbital-map-calibration-report.json \
  --dry-run
```

Revisar RMSE, residual maximo, dispersion en los tres ejes, hash de entrada,
`CameraInfo` y referencia RGB. Solo despues, con operador responsable, aceptar
el artefacto exacto:

```bash
sha256sum /ruta/privada/correspondencias.json
.venv/bin/python tools/prepare_orbital_map_calibration.py \
  /ruta/privada/correspondencias.json \
  --output-manifest var/go2_lab_capture/orbital-map-calibration.json \
  --report var/go2_lab_capture/orbital-map-calibration-report.json \
  --accept --expect-input-sha256 <sha256-de-la-entrada>
```

### 3. Comprobar TF E Inventario En Reposo

Primero confirmar que el manifiesto se puede consumir sin ROS:

```bash
PYTHONPATH=ros2_ws/src/bridges/perception_bridge \
  .venv/bin/python tools/publish_orbital_calibration_tf.py \
  --calibration var/go2_lab_capture/orbital-map-calibration.json \
  --dry-run
```

Con el Go2 aun bloqueado, exportar el manifiesto aceptado para la sesion segura.
`HARDWARE_SAFE_LAB` iniciara el publicador versionado antes de YOLO, lo anotara
en `pids.env` y lo cerrara con `stop_go2_lab_safe_voice.sh`. No iniciar una
segunda copia manual del mismo TF:

```bash
export TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED=1
export TFG_PRIMARY_CAMERA_CALIBRATION_PATH="$PWD/var/go2_lab_capture/orbital-map-calibration.json"
export TFG_PRIMARY_CAMERA_CALIBRATION_SHA256="$(sha256sum "$TFG_PRIMARY_CAMERA_CALIBRATION_PATH" | awk '{print $1}')"
export TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT="$(${PYTHON:-python3} - "$TFG_PRIMARY_CAMERA_CALIBRATION_PATH" <<'PY'
import json
import sys
from pathlib import Path

print(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["validation"]["calibrated_at"])
PY
)"
export TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS=86400
export TFG_PRIMARY_CAMERA_CALIBRATION_TF_AUTOSTART=1
```

Iniciar despues el runtime `HARDWARE_SAFE_LAB` normal. Confirmar de forma
read-only en `orbital_calibration_tf.log` y en health que:

```text
calibration_valid=true
object_frame_tf_valid=true
localized_count>=1              # si YOLO observa una clase aceptada
robot_pose_tf_valid=false        # esperado mientras no haya odometria/TF de base
robot_pose_ready=false
motion_ready_count=0
```

El resultado correcto en reposo no es una orden de movimiento, sino un
inventario espacial consistente y un bloqueo explicado: falta la pose fresca
del Go2 para aproximarse.

### 4. Cierre De La Cadena Del Robot

En una sesion posterior, no simultanea con una prueba improvisada, validar la
fuente de odometria/localizacion y la cadena `map -> odom -> base` mediante
telemetria y transformaciones frescas. Repetir la observacion de botella verde,
pelota naranja y pelota azul en varias posiciones y conservar capturas, depth,
TF, health e inventario. Una discrepancia, TF caducado, cambio de soporte o
perdida de sincronizacion debe devolver el sistema a observacion 2D o a
`MAP_LOCALIZED_NO_ROBOT_POSE`, nunca a una aproximacion estimada.

## Pose Del Go2 Con Panel ArUco Rigido

La telemetria observada en reposo no aporto un `map -> odom -> base` utilizable.
Como ruta independiente de preparacion se incluye un puente de observacion
ArUco: una D455 fija ve un panel rigido de varios marcadores adherido al lomo
superior del Go2 y compone:

```text
map -> orbital_camera -> aruco_marker -> go2_orbital_base
```

No se trata de un marcador de zona sobre el suelo. El panel debe viajar con el
robot, permanecer rigido, no ocultar sensores ni partes moviles, y usar al
menos dos etiquetas visibles a la vez. El frame de salida inicial es
`go2_orbital_base`, deliberadamente distinto de `base_link`: asi no puede
sobrescribir la TF del fabricante ni convertirse por accidente en autoridad de
navegacion.

### Geometria Que Debe Medirse

1. Generar etiquetas dedicadas, por ejemplo IDs 41 a 44 de `DICT_4X4_50`; no
   reutilizar los indicadores de inspeccion ya distribuidos por el laboratorio.
2. Montarlas en un panel plano rigido, con lados conocidos, frente a la orbital
   durante toda la prueba. Medir el tamano impreso efectivo de cada etiqueta,
   no solo el tamano declarado por el fichero PNG.
3. Medir `marker_T_base` para cada etiqueta: es la transformacion que expresa
   las coordenadas del frame base elegido en el frame del marcador. Debe
   obtenerse de una plantilla mecanica/CAD o de una medicion repetible, no de
   una estimacion visual de cinta metrica.
4. Mantener la D455 inmovil y aceptar antes su propio manifiesto
   `map -> camera`. Si cambia soporte, encuadre, CameraInfo o revision de mapa,
   caducan tanto esa calibracion como la evidencia del panel.

El generador ya permite crear IDs concretos, pero sus imagenes siguen siendo
material de preparacion; no constituyen una calibracion:

```bash
cd /home/tfgold/TFG/TFG
./scripts/generate_lab_markers.sh \
  --output var/go2_lab_capture/aruco-go2-panel \
  41 42 43 44
```

Copiar la plantilla al directorio privado de la sesion y sustituir todos los
`UNSET` por medidas reales. Solo entonces se cambia `enabled` a `true`:

```bash
cp config/lab/orbital_aruco_base_pose.template.json \
  var/go2_lab_capture/go2-static-lab-20260730/orbital-aruco-panel.json
```

La plantilla exige `schema=tfg.perception.orbital_aruco_panel.v1`,
`map_frame`, `camera_frame`, un `base_frame` candidato y una lista de
marcadores con `id`, `marker_size_m` y `marker_T_base`. Una plantilla, una
geometria incompleta, IDs duplicados o un cuaternion no unitario fallan antes
de iniciar ROS.

### Arranque Y Validacion Estatica

Con la D455, el TF estatico `map -> camera` aceptado y el Go2 aun bloqueado,
primero validar la configuracion sin ROS ni red:

```bash
./scripts/run_orbital_aruco_base_pose.sh \
  --config var/go2_lab_capture/go2-static-lab-20260730/orbital-aruco-panel.json \
  --dry-run
```

Despues iniciar el puente en una terminal independiente. Solo suscribe RGB y
CameraInfo, consulta el TF `map -> camera`, publica un TF dinamico candidato y
emite health; no abre el SDK, no publica comandos ni modifica el perfil del
Centro de Control:

```bash
./scripts/run_orbital_aruco_base_pose.sh \
  --config var/go2_lab_capture/go2-static-lab-20260730/orbital-aruco-panel.json

ros2 topic echo /tfg/perception/orbital_base_pose_health --once
ros2 run tf2_ros tf2_echo map go2_orbital_base
```

Para no depender de inspeccion manual, el preflight dedicado conserva un JSON
privado con la validacion del panel y, en modo read-only, una muestra del health
y del TF candidato. No inicia el nodo ArUco, no publica ningun topico y no
concede autoridad de movimiento:

```bash
python3 tools/check_orbital_aruco_base_pose.py \
  --dry-run \
  --config privado/lab/orbital_aruco_panel.json

source scripts/source_ros_env.sh
python3 tools/check_orbital_aruco_base_pose.py \
  --live-read-only \
  --config privado/lab/orbital_aruco_panel.json \
  --evidence-dir var/go2_lab_capture/orbital_aruco_preflight
```

El segundo comando solo se ejecuta despues de arrancar el nodo candidato en el
dominio local de la D455. Un `PASS` prueba que el candidato estaba fresco y era
observable; no equivale a validacion de navegacion ni activa el Go2.

El health solo declara `available=true` cuando varios marcadores producen una
pose coherente dentro de los limites configurados. Al perder un marcador,
superar la dispersion o quedar antiguo, deja de publicar una pose fresca y
mantiene `motion_authority=none`.

Una vez repetida la comprobacion en varias poses estaticas manuales y revisados
los errores, se puede configurar temporalmente a YOLO para calcular solo la
geometria relativa contra el frame candidato:

```bash
export TFG_PERCEPTION_BASE_FRAME=go2_orbital_base
export TFG_PERCEPTION_ROBOT_POSE_HEALTH_TOPIC=/tfg/perception/orbital_base_pose_health
```

El puente YOLO exige entonces que ese health sea fresco, que el `base_frame`
coincida y que el productor declare `motion_authority=none`. Si falla alguno,
vuelve a `MAP_LOCALIZED_NO_ROBOT_POSE`. Esta configuracion sigue destinada a
`HARDWARE_SAFE_LAB`; no activa movimiento ni sustituye geocerca, LiDAR, planner,
SafetySupervisor o autorizacion humana.

## Criterios De Aceptacion Del Cierre Software

- El ajuste rechaza evidencia incompleta, coplanar o por encima de umbral.
- El manifest requiere `enabled=true`, hash fijado, identidad de camara,
  `CameraInfo`, mapa y fecha dentro de vigencia.
- El TF publicado coincide con la calibracion; no se sintetiza desde la camara
  frontal ni desde el LiDAR.
- El panel ArUco candidato exige dos o mas marcadores rigidos coherentes, un
  `map -> camera` medido y health fresco; publica inicialmente un frame aislado
  y nunca reemplaza `base_link` sin una decision posterior explicita.
- YOLO rechaza un `go2_orbital_base` candidato si falta su health correlacionado
  o si este queda caducado; conserva el objeto en `map` sin distancia ni goal.
- YOLO conserva cajas e inventario 2D cuando falla profundidad, TF o frescura.
- Una coordenada `map` sin pose de robot se muestra como observacion y no tiene
  `distance_m`, `bearing_deg` ni `approach_goal`.
- `motion_target_ready` sigue falso hasta completar los gates independientes.

## Limites Declarados

Este cierre prepara y prueba contratos de software, no valida movimiento real.
No acredita navegacion fisica, precision metrica de la D455 en el laboratorio,
precision del panel ArUco, fusion RGB-D/LiDAR, manipulacion del D1 ni parada certificada. Cualquier
micro-movimiento futuro debe ejecutarse bajo un objetivo nuevo, con supervisor
presente, area despejada, geocerca conservadora, limite de distancia/velocidad,
criterio de abortar y evidencia nueva.

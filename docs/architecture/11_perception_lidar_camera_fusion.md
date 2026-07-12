# Inventario Perceptivo Y Validacion Espacial

## Decision

El inventario perceptivo separa objetos observados de objetivos listos para
movimiento.

El Centro de Control y el HRI pueden mostrar todos los objetos percibidos, pero
solo habilitan movimiento hacia un objeto cuando existe un contrato explicito de
validacion espacial:

```text
camara / detector -> clase, color, confianza
depth / LiDAR / ground truth de simulacion -> distancia y validacion de objetivo
SafetySupervisor -> autorizacion final
```

Esto mantiene la interaccion natural sin convertir una deteccion solo visual en
un objetivo navegable.

## Contrato Runtime

Cada deteccion normalizada por el gateway expone:

- `localized`: el inventario contiene datos metricos o un `approach_goal`.
- `validated`: la deteccion paso confianza y fuente espacial fiable.
- `motion_target_ready`: el objeto puede ofrecerse como objetivo de movimiento.
- `spatial_validation`: fuente, modalidad, estado y motivo legible.

Fuentes que pueden habilitar movimiento:

- `depth_camera_info_tf`
- `depth_tf`
- `yolo26_depth_camera_info_tf`
- `lidar_fusion`
- `pointcloud_fusion`
- `scan_fusion`
- `yolo26_lidar_fusion`
- `semantic_discovery_ground_truth` solo en simulacion

## Implementacion LaserScan

El backend incluye una asociacion conservadora y testeable en
`perception_bridge/lidar_fusion.py`. El nodo `yolo26_perception_node` puede usarla
como respaldo cuando no dispone de profundidad alineada:

1. proyecta el centro y ancho horizontal de la caja a bearing mediante
   `CameraInfo`;
2. aplica exclusivamente el offset yaw calibrado entre camara y LiDAR;
3. exige timestamps de imagen y `LaserScan` separados como maximo por el umbral
   calibrado (`0.2 s` por defecto);
4. selecciona haces de `LaserScan` dentro de la ventana visual;
5. separa superficies por rango y exige un unico cluster coherente que cruce el
   eje central visual; descarta rangos no finitos, escasos, dispersos o ambiguos;
6. transforma el punto horizontal desde el frame del scan al frame `map` mediante
   TF consultado en el timestamp del scan;
7. publica `yolo26_lidar_fusion` solo si todo lo anterior es valido.

La profundidad alineada conserva prioridad. Si ni depth ni LiDAR aportan una
localizacion valida, el mismo frame se publica como inventario 2D y no habilita
movimiento.

Un frame puede contener resultados mixtos. El registro del barrido conserva los
objetos ya localizados y anade las detecciones actuales sin geometria como
entradas `*_2d_*`. Estas ultimas permanecen visibles para dialogo y recuento,
pero no incluyen coordenadas ni `approach_goal`. Una observacion 2D nunca hace
desaparecer el inventario espacial acumulado ni hereda su autorizacion de
movimiento.

La fusión LiDAR esta desactivada por defecto:

```yaml
lidar:
  enabled: false
  calibration_validated: false
  camera_to_scan_yaw_deg: 0.0
```

Para activarla en laboratorio deben conocerse el topic y frame reales del scan,
existir TF hacia `map`, y haberse medido el offset yaw. La activacion explicita se
hace mediante el lanzador gobernado:

```bash
./scripts/run_yolo26_perception.sh \
  --profile HARDWARE_SAFE_LAB \
  --device auto \
  --scan-topic /scan \
  --lidar \
  --lidar-calibration-validated \
  --lidar-camera-yaw-deg <valor_medido>
```

`calibration_validated:=true` es evidencia operativa, no una forma de omitir la
calibracion. No debe activarse con el valor cero por comodidad salvo que la
medicion demuestre que ambos ejes estan alineados.

El health publica `image_scan_delta_seconds` y `timestamps_synchronized`. Si los
drivers no comparten reloj o entregan stamps invalidos, la salida permanece 2D;
no se sustituye esa evidencia por el tiempo de recepcion local.

Una pose visual no declarada como fiable sigue apareciendo en el inventario, pero
las acciones de movimiento quedan bloqueadas con motivo.

## Limites

Un detector 2D no proporciona posicion 3D fiable por si solo.

Con LiDAR 2D se puede validar ocupacion horizontal, bearing y distancia para
navegacion. No se debe afirmar pose 3D fina, altura del objeto ni precision de
agarre sin calibracion y fusion sensorial adicional.

La asociacion 2D tampoco demuestra por si sola que el haz intersecte todo el
volumen visual. Objetos bajos, transparentes o estrechos pueden no producir eco;
en ese caso el sistema falla cerrado y mantiene solo la observacion visual.

## Comportamiento Del Centro De Control

El panel de percepcion muestra si un objeto esta listo para movimiento o es solo
observacion. El usuario puede consultar opciones del objeto, pero `Acercarse`
queda deshabilitado cuando `motion_target_ready` es falso.

El grafo conserva visibles los objetos no listos para movimiento. Asi el robot
puede explicar lo que ve sin romper la frontera de seguridad entre percepcion y
movimiento.

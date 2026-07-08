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

Una pose visual no declarada como fiable sigue apareciendo en el inventario, pero
las acciones de movimiento quedan bloqueadas con motivo.

## Limites

Un detector 2D no proporciona posicion 3D fiable por si solo.

Con LiDAR 2D se puede validar ocupacion horizontal, bearing y distancia para
navegacion. No se debe afirmar pose 3D fina, altura del objeto ni precision de
agarre sin calibracion y fusion sensorial adicional.

## Comportamiento Del Centro De Control

El panel de percepcion muestra si un objeto esta listo para movimiento o es solo
observacion. El usuario puede consultar opciones del objeto, pero `Acercarse`
queda deshabilitado cuando `motion_target_ready` es falso.

El grafo conserva visibles los objetos no listos para movimiento. Asi el robot
puede explicar lo que ve sin romper la frontera de seguridad entre percepcion y
movimiento.

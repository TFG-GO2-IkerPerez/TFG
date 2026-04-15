# Versiones y compatibilidad

## Stack oficial

| Capa | Version o politica |
| --- | --- |
| SO hardware | Ubuntu 22.04 LTS nativo |
| ROS 2 | Humble |
| Middleware | `rmw_cyclonedds_cpp` |
| Base Docker | `osrf/ros:humble-desktop` |
| Desarrollo Windows | Docker Desktop con backend Linux interno |

## Dependencias externas fijadas

El manifiesto [deps/robot.repos](C:\TFG\TFG\deps\robot.repos) bloquea commits concretos para:

- `unitree_sdk2`
- `unitree_sdk2_python`
- `unitree_ros2`

## Compatibilidad operativa

### Soportado

- Windows para `dev`, `voice`, `sim` y validacion de release
- Ubuntu 22.04 nativo para `dev`, `voice`, `sim`, validacion de release, `hw` y `hw-release`

### No homologado

- hardware real sobre Docker Desktop en Windows
- cualquier ruta de ejecucion que se salga del stack soportado documentado en este repositorio

## Politica de cambio

No se cambia una version base sin actualizar:

- `deps/robot.repos`
- Dockerfiles
- workflows
- docs
- snapshot de estado

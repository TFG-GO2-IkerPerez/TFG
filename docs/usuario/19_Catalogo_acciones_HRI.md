# Catalogo de acciones HRI permitidas

Estado: validado en simulacion Ubuntu/ROS2 el **2026-05-27**.

Este documento define que puede aceptar la interfaz de voz. Toda accion fuera de este catalogo debe quedar como `unknown` y bloquearse antes de llegar al runtime.

## Principios

- La locomocion base se ejecuta realmente en Gazebo mediante TurtleBot3, `/cmd_vel`, `/odom` y Nav2.
- El mundo Gazebo, el mapa Nav2 y el perimetro del geofence proceden del mismo catalogo semantico versionado.
- La percepcion, ArUco, objetivo amarillo y brazo D1 son mocks ROS explicitos y sustituibles.
- La navegacion autonoma requiere confirmacion humana.
- El geofence bloquea objetivos fuera del area permitida.
- El abort a zona segura esta permitido siempre como accion prioritaria.
- La parada extrema directa usa `stop` y no debe iniciar navegacion posterior.
- El robot real Go2/D1 no se toca en esta fase.

## Movimiento directo

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `move_forward` | `robot, avanza medio metro` | `/cmd_vel` acotado por odometria | distancia maxima y velocity clamp | `smoke_voice_nav2_motion.sh` |
| `move_backward` | `robot, retrocede medio metro` | `/cmd_vel` acotado por odometria | distancia maxima y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `turn_left` | `robot, gira izquierda 45 grados` | `/cmd_vel.angular.z` acotado por odometria | giro maximo y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `turn_right` | `robot, gira derecha 45 grados` | `/cmd_vel.angular.z` acotado por odometria | giro maximo y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `stop` | `robot para` | publica cero en `/cmd_vel` | permitido siempre | `smoke_voice_nav2_action_catalog.sh` |

## Navegacion conocida por mapa

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `go_to_pose` | `robot, navega a x 1 y 2` | Nav2 `NavigateToPose` | confirmacion y geofence | `smoke_voice_nav2_contract.sh` |
| `go_to_pose` con zona | `robot, ve al punto 32` | Nav2 a `checkpoint_32` | confirmacion y geofence | `smoke_voice_nav2_action_catalog.sh` |
| `return_home` | `robot, vuelve al origen` | Nav2 a zona segura | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `go_to_charging_station` | `robot, ve a la estacion de carga` | Nav2 a estacion de carga | confirmacion y geofence | `smoke_voice_nav2_action_catalog.sh` |

## Patrullas y exploracion

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `patrol_route` | `robot, patrulla la ruta de inspeccion` | secuencia Nav2 de waypoints | confirmacion y preempcion | `smoke_voice_nav2_contract.sh` |
| `patrol_hazardous_zones` | `robot, patrulla las zonas peligrosas` | secuencia Nav2 con dwell-time | confirmacion y preempcion | `smoke_voice_nav2_stress.sh` |
| `explore_environment` | `robot, explora el laboratorio` | ruta semantica de exploracion mock | confirmacion y preempcion | `smoke_voice_nav2_action_catalog.sh` |

`explore_environment` no se vende todavia como Frontier-Based Exploration real en la demo principal. Simula una exploracion semantica sobre zonas ya modeladas para demostrar el contrato HRI. El paquete ya incluye el nodo opcional `active_exploration_node`, con algoritmo de fronteras sobre `nav_msgs/msg/OccupancyGrid` y cliente Nav2 `NavigateToPose`, pero no se lanza por defecto para no interferir con la demo estable hasta activar SLAM real con mapa consistente.

## Percepcion y vision

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `take_snapshot` | `robot, captura camara externa` | actualiza topic mock `sensor_msgs/msg/Image` | lectura, permitido | `smoke_voice_nav2_contract.sh` |
| `approach_marker` | `robot, acercate al marcador aruco 23` | ArUco mock -> Nav2 | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `inspect_marker` | `robot, inspecciona el marcador aruco 23` | Nav2 + inspeccion mock | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `find_visual_target` | `robot, busca el punto amarillo` | busqueda visual mock -> Nav2 | confirmacion y geofence | `smoke_voice_nav2_action_catalog.sh` |
| `inspect_hazard_zone` | `robot, inspecciona el vertido peligroso` | Nav2 + camara mock | confirmacion y geofence | `smoke_voice_nav2_stress.sh` |

La diferencia entre `ve al punto 32` y `busca el punto amarillo` es intencionada:

- `punto 32` es un destino conocido en el mapa semantico;
- `punto amarillo` representa una tarea perceptiva, por ahora mock, que en robot real dependera de camara/ArUco/OpenCV.

El gateway expone tambien `/api/environment` y `/api/update-environment`. El nodo opcional `circuit_analyzer_node` puede alimentar ese estado vivo desde imagenes ROS; en la demo actual se mantiene como infraestructura preparada, no como percepcion real calibrada.

## Brazo D1 mock

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `arm_ready` | `robot, prepara brazo` | marcador D1 mock + `JointState` | confirmacion | `smoke_voice_nav2_contract.sh` |
| `arm_stow` | `robot, recoge brazo` | marcador D1 mock + `JointState` | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `gripper_open` | `robot, abre pinza` | estado mock de pinza | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `gripper_close` | `robot, cierra pinza` | estado mock de pinza | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `pick_marker_object` | `robot, recoge la muestra del marcador aruco 23` | Nav2 + agarre mock | confirmacion | `smoke_voice_nav2_contract.sh` |

## Sistema y seguridad

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `report_status` | `robot, estado` | lectura de estado runtime | permitido siempre | `smoke_voice_nav2_action_catalog.sh` |
| `emergency_abort_to_safe_zone` | `robot, aborta emergencia a zona segura` | cancela cola, STOP y Nav2 a zona segura | prioridad maxima | `smoke_voice_nav2_stress.sh` |

Ademas del comando verbal `robot para`, la interfaz web expone `POST /api/emergency-stop` y el escritorio instala `V2 05 PARADA EXTREMA`. El endpoint intenta publicar `Twist` cero en `/cmd_vel` y fuerza la accion `stop`; el script `scripts/emergency_stop_sim.sh` repite el pulso cero desde fuera del contenedor en el dominio de simulacion. Este canal es intencionadamente distinto de `emergency_abort_to_safe_zone`, porque no genera una nueva ruta despues de detener.

## Validacion

Comandos principales:

```bash
./scripts/smoke_tfg_semantic_world.sh
./scripts/smoke_voice_nav2_motion.sh
./scripts/smoke_voice_nav2_contract.sh
./scripts/smoke_voice_nav2_action_catalog.sh
./scripts/smoke_voice_nav2_stress.sh
```

El smoke de catalogo audita que `/api/action-contract` expone todas las acciones permitidas, que cada ejemplo se parsea y se ejecuta contra el gateway ROS, y que las acciones visuales parten de una zona segura alcanzada por Nav2. El smoke de stress exige retorno fisico a zona segura mediante `/odom` tras un aborto prioritario y valida que un objetivo encerrado falle limpiamente.

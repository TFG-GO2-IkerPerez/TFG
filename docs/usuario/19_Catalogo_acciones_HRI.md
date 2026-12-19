# Catalogo de acciones HRI permitidas

Estado: validado offline y preparado para validacion ROS integrada en
Ubuntu/ROS2 el **2026-06-18**.

> **Decision vigente (2026-07-17).** Este catalogo solo demuestra acciones D1
> en Gazebo: D1 no se conecta ni publica hacia hardware Go2. Cuando exista, la
> camara orbital externa es la fuente primaria y la camara Go2 es auxiliar de
> diagnostico. Un 360 solo puede ser fallback acotado y explicitamente
> justificado por cobertura LiDAR o percepcion. `SafetySupervisor` autoriza y
> `action_state` es la verdad de ejecucion y resultado. Las rutas de D1 real
> que aparezcan mas abajo son decisiones historicas superadas.

Este documento define que puede aceptar la interfaz de voz. Toda accion fuera de este catalogo debe quedar como `unknown` y bloquearse antes de llegar al runtime.

## Principios

- La locomocion base por defecto se ejecuta realmente en Gazebo mediante Go2 visual y Nav2; el brazo Z1 es un proxy D1-T exclusivamente simulado. La velocidad pasa por la cadena fail-closed `/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe` (la base solo escucha `/cmd_vel_safe`) y se observa por `/odom`. Las celdas que mencionan `/cmd_vel` mas abajo se refieren a esa cadena filtrada. TurtleBot3 solo se usa con el fallback explicito `turtlebot_legacy`.
- Un filtro keepout de costmap replica el geofence del SafetySupervisor dentro de Nav2: un objetivo directo fuera del area segura lo rechaza Nav2 aunque se salte la capa HRI.
- El mundo Gazebo, el mapa Nav2 y el perimetro del geofence proceden del mismo catalogo semantico versionado.
- La percepcion, ArUco, objetivo amarillo y brazo D1 son mocks ROS explicitos y sustituibles.
- En `SIMULATION`, las acciones seguras del catalogo se envian automaticamente y el progreso se anuncia con `action_state`; los perfiles reales conservan confirmacion humana.
- El geofence bloquea objetivos fuera del area permitida.
- El abort a zona segura esta permitido siempre como accion prioritaria.
- La parada logica/directa usa `stop` y no debe iniciar navegacion posterior.
- El modo real `HARDWARE_SAFE_LAB` queda bloqueado para movimiento por defecto
  mientras no exista evidencia presencial de parada, sensores y zona validada.
- El contrato HTTP separa perfiles por accion: `SIMULATION`, `HARDWARE_SAFE_LAB`,
  `HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB`, `HARDWARE_ARM_LAB` y
  `HARDWARE_FULL_LAB`; los perfiles con movimiento estan implementados como
  rutas auditadas/gated, no como validacion fisica ya completada.
- La auditoria viva del contrato esta en `GET /api/hri-contract-audit`: resume acciones por perfil, matriz de affordances por objeto y cobertura de ejemplos/perfiles.

## Auditoria viva del contrato

La interfaz y los tests no dependen de leer este documento a mano. El gateway expone:

```text
GET http://127.0.0.1:8000/api/hri-contract-audit
```

Ese endpoint devuelve:

- `profile_summary`: cuantas acciones estan disponibles, pendientes o bloqueadas en `SIMULATION`, `lab_safe` y `lab_micro`;
- `actions`: accion, target, safety, adapter, ejemplos y bucket por perfil;
- `object_affordance_matrix`: acciones permitidas/bloqueadas por `bottle`, `ball`, `marker`, `person`, `unknown`, zonas, etc.;
- `action_group_coverage`: cobertura de grupos cerrados (`conversation`, `read_only`, `base_motion`, `perception`, `manipulation`, `safety`) separando acciones ejecutables y pseudoacciones de dialogo;
- `safety_coverage`: acciones con ejemplos, acciones con perfiles, objetos con bloqueos de contacto y referencias colgantes del grafo.

La regla de aceptacion es que toda accion ejecutable tenga ejemplos, perfiles y adapter; que toda clase de objeto tenga affordances seguras antes de aparecer como opcion de voz; y que ningun grupo cerrado del grafo apunte a una accion fantasma.

Para entrega tecnica, revision o CI tambien existe exportacion offline sin abrir ROS ni GUI:

```bash
python tools/export_hri_contract_audit.py --check
```

La salida queda en:

```text
var/reports/hri_contract_audit/latest.json
var/reports/hri_contract_audit/latest.md
```

El JSON conserva los payloads completos de `/api/action-contract`,
`/api/hri-contract-audit` y `/api/assistant-capabilities`. El Markdown resume la
matriz de perfiles por accion y la matriz de affordances por objeto para poder
mostrarla sin depender del navegador.

El catalogo no presupone que el laboratorio tenga objetos especiales. La fase real se plantea como un **kit portable de interaccion** que se puede llevar al laboratorio de robotica: pelota, cubo blando/espuma, cono o baliza, botella vacia, caja ligera, vaso/taza vacio, herramienta visible y marcadores ArUco. Cada objeto entra en una clase cerrada con affordances conocidas antes de permitir movimiento o contacto.

| Objeto | Permitido | Bloqueado |
|---|---|---|
| `bottle` | foto, inspeccion, agarre mock en simulacion | empujar, patear, arrastrar |
| `cup` | foto, inspeccion, agarre simulado en Gazebo | empujar, patear, arrastrar o transportar en Go2 |
| `ball` | foto, aproximacion, empuje mock suave y acotado | agarre sin herramienta validada |
| `soft_object` | foto, inspeccion, aproximacion, empuje o agarre mock | patear o transportar; D1 solo se demuestra en Gazebo |
| `box` | foto, inspeccion, aproximacion validada | empujar, patear, transportar sin D1 |
| `cone` | foto, inspeccion, pedir marcador, referencia visual | empujar, patear, agarrar |
| `tray` | foto, inspeccion, aproximacion y sujecion simulada | empujar, patear, transportar o agarrar en Go2 |
| `tool` | foto, inspeccion y pedir marcador | empujar, patear, usar o agarrar en Go2 |
| `person` | conversacion, estado, permiso, foto con permiso explicito | seguimiento/foto/contacto sin consentimiento |
| `unknown` | foto, pedir etiqueta, inspeccion sin contacto | empujar, agarrar, patear, pulsar |

## Movimiento directo

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `move_forward` | `robot, avanza medio metro` | `/cmd_vel` acotado por odometria | distancia maxima y velocity clamp | `smoke_voice_nav2_motion.sh` |
| `move_backward` | `robot, retrocede medio metro` | `/cmd_vel` acotado por odometria | distancia maxima y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `turn_left` | `robot, gira izquierda 45 grados` | `/cmd_vel.angular.z` acotado por odometria | giro maximo y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `turn_right` | `robot, gira derecha 45 grados` | `/cmd_vel.angular.z` acotado por odometria | giro maximo y velocity clamp | `smoke_voice_nav2_action_catalog.sh` |
| `stop` | `robot para` | publica cero en `/cmd_vel` | permitido siempre | `smoke_voice_nav2_action_catalog.sh` |

En Go2 real sin mapa, `move_forward`, `move_backward`, `turn_left` y `turn_right` se reconocen pero quedan bloqueadas por `SafetySupervisor(target_mode=HARDWARE)`. No se habilitan por voz hasta validar parada real, canal Unitree y limites fisicos.

Subconjunto preparado para la siguiente fase fisica, todavia bloqueado por defecto:

| Voz | Parseo | Limite previsto | Estado inicial en laboratorio |
|---|---|---|---|
| `robot, avanza 20 centimetros` | `move_forward`, `distance_m=0.2` | 0.20 m | reconocido y bloqueado |
| `robot, retrocede diez centimetros` | `move_backward`, `distance_m=0.1` | 0.10 m | reconocido y bloqueado |
| `robot, gira izquierda 15 grados` | `turn_left`, `degrees=15` | 15 grados | reconocido y bloqueado |

Estos comandos no pertenecen a la demo grande de Gazebo; son la bateria de laboratorio real para cuando se valide parada hardware y zona fisica despejada.

## Zonas semanticas HRI

| Entidad | Ejemplos de voz | Permitido | Bloqueado |
|---|---|---|---|
| `safe_zone` | `robot, ve a la zona segura`, `vuelve al punto seguro` | retorno, parada, recuperacion, snapshot | continuar tras emergencia sin reset |
| `charging_station` | `que hago en la zona de carga`, `ve a la estacion de carga` | navegacion simulada, snapshot, inspeccion | tocar cargador o empujar infraestructura |
| `inspection_zone` | `ve a la zona de inspeccion` | navegacion simulada, snapshot, inspeccion | contacto con equipos desconocidos |

Estas zonas viven en el mismo grafo de affordances que los objetos. La diferencia es que no son manipulables: sirven como destinos, referencias de recuperacion o zonas de observacion.

## Navegacion conocida por mapa

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `go_to_pose` | `robot, navega a x 1 y 2` | Nav2 `NavigateToPose` | confirmacion y geofence | `smoke_voice_nav2_contract.sh` |
| `go_to_pose` con zona | `robot, ve al punto 32` | Nav2 a `checkpoint_32` | confirmacion y geofence | `smoke_voice_nav2_action_catalog.sh` |
| `return_home` | `robot, vuelve al origen` | Nav2 a zona segura | confirmacion | `smoke_voice_nav2_action_catalog.sh` |
| `go_to_charging_station` | `robot, ve a la estacion de carga` | Nav2 a estacion de carga | confirmacion y geofence | `smoke_voice_nav2_action_catalog.sh` |

En Go2 real sin mapa, todas las acciones Nav2 quedan bloqueadas. Primero hay que construir mapa, estabilizar `map -> odom -> base_link` y fijar geofence real del laboratorio.

## Patrullas y exploracion

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `patrol_route` | `robot, patrulla la ruta de inspeccion` | secuencia Nav2 de waypoints | confirmacion y preempcion | `smoke_voice_nav2_contract.sh` |
| `patrol_hazardous_zones` | `robot, patrulla las zonas peligrosas` | secuencia Nav2 con dwell-time | confirmacion y preempcion | `smoke_voice_nav2_stress.sh` |
| `explore_environment` | `robot, explora el laboratorio` | refresco del inventario desde la camara orbital externa | automatico; no gira la base | `smoke_voice_nav2_action_catalog.sh` |
| `guided_demo_route` | `inicia la ruta guiada de objetos` | Nav2 por objetivos con pausa interactiva | confirmacion y parada en cada objetivo | `smoke_hri_guided_routes.sh` |
| `continue_guided_route` | `siguiente objetivo` | reanuda la ruta guiada activa | solo con ruta activa | `smoke_hri_guided_routes.sh` |

`explore_environment` actualiza el inventario mediante la camara orbital externa y no exige un giro de la base. No se presenta como Frontier-Based Exploration real. El paquete conserva el nodo opcional `active_exploration_node`, con algoritmo de fronteras sobre `nav_msgs/msg/OccupancyGrid` y cliente Nav2 `NavigateToPose`, pero no se lanza por defecto para no interferir con el flujo estable hasta activar SLAM real con mapa consistente.

### Recorridos guiados interactivos

El escenario `lab_semantic` incorpora dos recorridos controlados:

| Ruta | Frase de inicio | Objetivos | Decisiones en cada parada |
|---|---|---|---|
| Objetos | `inicia la ruta guiada de objetos` | botella verde, pelota naranja, caja azul, boton rojo | foto, inspeccion o affordance segura del objeto; despues `siguiente objetivo` |
| Capacidades | `haz la demo guiada de capacidades` | ArUco 23, objetivo amarillo, estacion de carga, zona segura | inspeccion, estado o foto; despues `siguiente objetivo` |

El adaptador publica `phase=awaiting_choice` al llegar. Esa fase libera nuevas
ordenes normales, conserva la ruta activa y ofrece opciones exactas mediante
`suggested_next_actions` y metadatos `guided_*`. La ruta no avanza sola ni
anuncia finalizacion antes de que Nav2 confirme la llegada.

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

En laboratorio, YOLO26 es el detector de objetos obligatorio y ArUco mantiene la funcion de calibracion, referencia y zonas fijas. `take_snapshot` es lectura y se permite en modo hardware seguro; aproximarse a una deteccion sigue bloqueado hasta disponer de profundidad/lidar, TF y pose validada.

## Interacciones con objetos

| Accion | Ejemplo | Ejecucion en simulacion | Restriccion |
|---|---|---|---|
| `push_object` | `robot, empuja la pelota naranja` | Nav2 aproxima la base y ejecuta un empuje mock suave de hasta 0.25 m | solo `ball` o `soft_object`; nunca botella, caja o desconocido |
| `grasp_object` | `robot, coge la botella verde` | Nav2 aproxima la base y ejecuta agarre D1 mock | solo `bottle` o `soft_object` conocido |
| `press_button` | `robot, pulsa el boton rojo` | Nav2 aproxima la base y ejecuta un unico pulsado D1 mock | solo `button_red` conocido |

Estas acciones son compuestas cuando se lanzan fuera de una ruta: primero se
alcanza una pose de observacion segura mediante Nav2 y despues se ejecuta el
contacto mock. Dentro de una ruta guiada, la base ya esta en la pose segura y
solo se ejecuta la interaccion elegida. El `SafetySupervisor` valida clase,
identidad y limites tambien para llamadas directas a la API, por lo que la UI
no es la unica barrera.

En hardware Go2 estas acciones de brazo estan siempre bloqueadas: no existe
conexion ni publicacion D1. El contrato y los mocks solo se demuestran en
Gazebo.

## Kit fisico recomendado para laboratorio

El contrato vivo del kit esta disponible en:

```text
GET http://127.0.0.1:8000/api/lab-interaction-kit
```

Ese endpoint devuelve los objetos recomendados, clase HRI, fase recomendada, comandos de voz, acciones iniciales permitidas, acciones futuras tras validacion y elementos que no deben usarse al principio.

Para que cualquier persona pueda interactuar con el robot sin conocer robotica, el entorno real inicial debe prepararse con objetos simples y repetibles:

| Elemento fisico | Clase HRI | Uso recomendado | Regla de seguridad |
|---|---|---|---|
| Botella vacia o cerrada | `bottle` | localizar, fotografiar y ensayar agarre mock | no contacto real hasta D1 validado |
| Pelota blanda | `ball` | aproximacion y futuro empuje suave acotado | solo si zona despejada y parada real validada |
| Cubo de espuma / peluche | `soft_object` | objeto seguro para empuje controlado | mejor candidato para micro-interaccion real futura |
| Cono pequeno / baliza | `cone` | referencia visual, zona, llegada o inspeccion | no se empuja; delimita el espacio |
| Vaso/taza vacio | `cup` | demostrar fragilidad/derrame | no empujar ni transportar |
| Caja pequena vacia | `box` | inspeccion y aproximacion | no levantar por peso/desconocimiento |
| Herramienta visible | `tool` | inspeccion sin contacto | no usar ni agarrar |
| ArUco 23/32/40 | `marker` | referencia visual y destino seguro | no tocar fisicamente |

Este kit permite mostrar inteligencia aparente sin inventar capacidades: el robot diferencia que una pelota o un cubo blando pueden aceptar un empuje futuro, que un vaso no, que un cono sirve como referencia, que una herramienta no se usa sola y que un marcador sirve como objetivo visual.

## Brazo D1 mock

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `arm_ready` | `robot, prepara brazo` | marcador D1 mock + `JointState` | automatico en simulacion; bloqueado en Go2 | `smoke_voice_nav2_contract.sh` |
| `arm_stow` | `robot, recoge brazo` | marcador D1 mock + `JointState` | automatico en simulacion; bloqueado en Go2 | `smoke_voice_nav2_action_catalog.sh` |
| `gripper_open` | `robot, abre pinza` | estado mock de pinza | automatico en simulacion; bloqueado en Go2 | `smoke_voice_nav2_action_catalog.sh` |
| `gripper_close` | `robot, cierra pinza` | estado mock de pinza | automatico en simulacion; bloqueado en Go2 | `smoke_voice_nav2_action_catalog.sh` |
| `pick_marker_object` | `robot, recoge la muestra del marcador aruco 23` | Nav2 + agarre mock | automatico en simulacion; bloqueado en Go2 | `smoke_voice_nav2_contract.sh` |
| `grasp_object` | `robot, coge la botella verde` | aproximacion Nav2 + agarre D1 mock | objeto conocido; automatico en simulacion | `smoke_hri_guided_routes.sh` |
| `press_button` | `robot, pulsa el boton rojo` | aproximacion Nav2 + pulsado D1 mock | boton conocido; automatico en simulacion | `smoke_hri_guided_routes.sh` |

En hardware Go2, todas las acciones del brazo permanecen bloqueadas sin
excepcion; la demostracion visible de D1 se limita a Gazebo.

## Sistema y seguridad

| Accion | Ejemplo | Ejecucion actual | Seguridad | Smoke |
|---|---|---|---|---|
| `report_status` | `robot, estado` | lectura de estado runtime | permitido siempre | `smoke_voice_nav2_action_catalog.sh` |
| `emergency_abort_to_safe_zone` | `robot, aborta emergencia a zona segura` | cancela cola, STOP y Nav2 a zona segura | prioridad maxima | `smoke_voice_nav2_stress.sh` |

Ademas del comando verbal `robot para`, la interfaz web expone `POST /api/emergency-stop` y el escritorio instala `V2 05 PARADA SOFTWARE`. El icono ejecuta `scripts/tfg_emergency_stop.sh`, que selecciona la ruta activa del Centro de Control o del gateway y usa el fallback de `Twist` cero en simulacion solo cuando el ultimo modo no es `HARDWARE`. Este canal es logico/directo, no un E-stop fisico certificado, y es intencionadamente distinto de `emergency_abort_to_safe_zone`, porque no genera una nueva ruta despues de detener. El script `scripts/emergency_stop_sim.sh` sigue siendo el corte directo de simulacion desde fuera del contenedor.

En `HARDWARE` sin mapa, `emergency_abort_to_safe_zone` se interpreta como parada/abort logico sin navegar a zona segura. La navegacion de escape real queda pendiente de mapa y canal de parada homologado.

## Politica de despliegue

| Modo | Movimiento base | Vision | Brazo | Uso |
|---|---|---|---|---|
| `SIMULATION` | real en Gazebo/Nav2 | mock ROS sustituible | mock ROS sustituible | exposicion y smokes |
| `HARDWARE_SAFE_LAB` | bloqueado por defecto | lectura/camara permitida | bloqueado | laboratorio sin mapa |
| `HARDWARE_MICRO_LAB` | implementado y gated | ArUco/snapshot primero | bloqueado | 20 cm / 15 grados tras parada validada |
| `HARDWARE_MAPPED_LAB` | implementado y gated | requiere mapa/localizacion | bloqueado | solo tras mapa real, geofence y parada fisica |
| `HARDWARE_ARM_LAB` | no aplicable a D1 | lectura/camara orbital primaria | D1 bloqueado | ruta historica superada; D1 solo Gazebo |
| `HARDWARE_FULL_LAB` | implementado como perfil final gated | requiere sensores reales | D1 bloqueado | no habilita D1 |

## Endpoints de auditoria

```bash
curl http://127.0.0.1:8000/api/action-contract
curl http://127.0.0.1:8000/api/lab-plan
```

`/api/action-contract` lista todas las acciones y su estado por perfil. `/api/lab-plan` lista la zona fisica inicial, fases de laboratorio, marcadores ArUco 23/32/40 y frases recomendadas para la primera sesion.

## Puerta de integridad del contrato HRI

El contrato se valida con `scripts/smoke_hri_contract_integrity.sh`. Esta puerta comprueba que:

- todos los ejemplos de `/api/action-contract` parsean a su accion declarada;
- cada accion ejecutable tiene perfil `simulation/lab_safe/lab_micro`;
- las affordances permitidas y bloqueadas del grafo HRI apuntan a acciones reales o a pseudo-acciones declaradas;
- los grupos cerrados del grafo no referencian capacidades fantasma;
- los escenarios de demostracion principales siguen definidos.

## Validacion

Comandos principales:

```bash
./scripts/smoke_hri_contract_integrity.sh
./scripts/smoke_hri_dialogue_scenarios.sh
./scripts/smoke_hri_dialogue_playbooks.sh
./scripts/smoke_hri_guided_routes.sh
./scripts/smoke_lab_voice_cheatsheet.sh
./scripts/smoke_tfg_semantic_world.sh
./scripts/smoke_voice_nav2_motion.sh
./scripts/smoke_voice_nav2_contract.sh
./scripts/smoke_voice_nav2_action_catalog.sh
./scripts/smoke_voice_nav2_object_goals.sh
./scripts/smoke_voice_nav2_stress.sh
```

El smoke de catalogo audita las **28 acciones ejecutables** de
`/api/action-contract`, que cada ejemplo se parsea y se ejecuta contra el
gateway ROS, y que las acciones visuales parten de una zona segura alcanzada
por Nav2. El smoke de objetos valida especificamente que las metas de
aproximacion a botella, pelota, caja y boton son puntos de observacion
alcanzables, no puntos de contacto dentro del margen del `collision_monitor`;
entre objetos vuelve a zona segura para probar cada affordance desde una pose
controlada. `smoke_hri_guided_routes.sh` recorre las ocho paradas interactivas,
comprueba `awaiting_choice`, ejecuta la affordance prevista y confirma que la
ruta sigue viva hasta la ultima decision. El smoke de stress exige retorno
fisico a zona segura mediante `/odom` tras un aborto prioritario y valida que
un objetivo encerrado falle limpiamente.

`smoke_hri_coverage_matrix.sh` genera ademas el informe offline de contrato en
`var/reports/hri_contract_audit/latest.md`, de forma que cada ejecucion deja una
evidencia humana y maquina-legible de acciones, perfiles y objetos.

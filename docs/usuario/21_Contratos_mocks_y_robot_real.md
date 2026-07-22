# Contratos, mocks y frontera con robot real

Estado: contratos vigentes revisados el **2026-06-14**.

> **Actualizacion de vigencia (2026-07-17).** Las propuestas de D1 real,
> `HARDWARE_ARM_LAB` y publicacion de brazo que se conservan como historial en
> este documento estan superadas. D1 es solo simulacion en Gazebo: no se
> conecta ni publica hacia hardware Go2. La camara orbital externa es primaria
> cuando existe; la camara Go2 es auxiliar de diagnostico. Un 360 solo es
> fallback acotado y justificado por cobertura LiDAR o percepcion.
> `SafetySupervisor` y `action_state` son la verdad de ejecucion y resultado.
>
> **Migracion visual (2026-07-21).** `go2_visual` es la apariencia por defecto
> en simulacion. Nav2, colisiones, odometria y laser siguen sobre una base
> diferencial oculta y validada. Esta migracion no habilita movimiento real.

## Objetivo

Este documento separa las capas del proyecto para no confundir la demo de simulacion con el Go2 real. La logica de alto nivel es comun, pero cada modo tiene un runtime distinto:

```text
Voz / texto
  -> FastAPI Voice Gateway
  -> RuleIntentParser
  -> SafetySupervisor
  -> TaskManager
  -> Runtime seleccionado por TFG_TARGET_MODE
       SIMULATION: Gazebo + Go2 visual + base diferencial oculta + Nav2 + mocks ROS
       HARDWARE_SAFE_LAB: UnitreeRealRuntime en lectura/auditoria
       HARDWARE_MICRO_LAB: micro-movimientos con flag explicito
       HARDWARE_MAPPED_LAB: navegacion real con mapa y flag explicito
       HARDWARE_ARM_LAB: entrada historica retirada para D1
       HARDWARE_FULL_LAB: perfil final supervisado
```

La regla actual es simple: **el perfil por defecto no envia movimiento al robot real**. El adaptador real ya existe, pero solo se arma con variables de entorno explicitas, confirmacion del usuario y transporte auditado. El transporte `ros2_topic` exige ademas autorizacion supervisada, informe presencial completo y el topic puente fijo `/tfg/go2/high_level_command`; no acepta topics vendor directos. La primera sesion con robot debe empezar por observabilidad, camara, rosbag y contrato de voz; los micro-movimientos se prueban solo si se decide activarlos presencialmente.

## Contrato Del Perfil Visual De Simulacion

`go2_visual` usa mallas oficiales Unitree Go2 vendorizadas para cubrir la planta
diferencial existente. Las ruedas, colisiones, laser, odometria, plugin
`diff_drive`, frames base y Nav2 se conservan aunque las ruedas no sean
visibles. Las patas Go2 son enlaces dinamicos ligeros, sin colision ni gravedad,
fijados a esa base; no impulsan el robot. La escena no valida dinamica
cuadrupeda, marcha, estabilidad ni contacto de patas.

El brazo visible usa mallas oficiales Unitree Z1 como aproximacion visual de
D1-T solo en simulacion. No se ha confirmado un CAD o URDF publico D1-T; por
ello no se afirma equivalencia geometrica y no se valida cinematica, dinamica,
cargas, fuerza, contacto ni hardware D1-T.

Los perfiles se seleccionan de forma explicita asi:

```bash
# Perfil visual por defecto.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic

# Fallback visual anterior.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile turtlebot_legacy --scenario lab_semantic
```

El launcher es exclusivamente de simulacion: fuerza `SIMULATION`, vacia la IP
del robot y mantiene en `0` los flags de movimiento, navegacion, brazo y
publicacion supervisada reales. Ninguno de estos comandos puede validar o
habilitar hardware.

## Modos de despliegue

| Perfil | Donde se usa | Movimiento | Vision | Brazo | Estado |
|---|---|---|---|---|---|
| `SIMULATION` | Ubuntu, Gazebo, RViz, Nav2 | base diferencial oculta en simulacion | mock ROS | aproximacion visual Z1/D1-T | operativo |
| `HARDWARE_SAFE_LAB` | Go2 real sin mapa | bloqueado | lectura real si hay topicos | bloqueado | operativo por defecto |
| `HARDWARE_MICRO_LAB` | Go2 real en zona marcada de unos 3 x 3 m, con primera subzona central | fuera de esta migracion; bloqueado por defecto | lectura + ArUco primero | D1-T bloqueado | contrato gated separado |
| `HARDWARE_MAPPED_LAB` | Go2 real con mapa | fuera de esta migracion; bloqueado por defecto | ArUco/camara real | D1-T bloqueado | contrato gated separado |
| `HARDWARE_ARM_LAB` | entrada historica D1 | no habilita D1 | camara orbital primaria si existe | D1 bloqueado | superado; D1 solo Gazebo |
| `HARDWARE_FULL_LAB` | sesion final supervisada | habilitable segun gates | camara orbital primaria si existe | D1 bloqueado | no habilita D1 |

La separacion se expone en:

```bash
curl http://127.0.0.1:8000/api/action-contract
curl http://127.0.0.1:8000/api/runtime-contract
curl http://127.0.0.1:8000/api/lab-plan
```

## Contrato runtime auditable

El endpoint `GET /api/runtime-contract` es la fuente rapida para revisar que el modo actual no mezcla simulacion y hardware:

| Campo | Significado |
|---|---|
| `target_mode` | `SIMULATION` o `HARDWARE`, tomado de `TFG_TARGET_MODE` |
| `deployment_profile` | perfil operativo: simulacion, laboratorio seguro, micro-lab, mapa real, D1 solo simulado o full-lab |
| `runtime_strategy` | runtime inyectado por el `TaskManager` |
| `safety_boundary` | limites que no puede saltarse el parser ni un LLM externo |
| `interfaces.simulation` | contratos ROS usados por Gazebo/Nav2/mocks |
| `interfaces.hardware_safe_lab` | acciones permitidas sin movimiento y topicos candidatos observados |
| `interfaces.hardware_micro_lab` | limites de micro-movimiento habilitables con flag explicito |
| `interfaces.hardware_mapped_lab` | navegacion real habilitable con mapa, TF y flag explicito |
| `interfaces.hardware_arm_lab` | entrada historica; D1 permanece solo en simulacion |

Validacion sin robot:

```bash
./scripts/smoke_runtime_contract.sh
```

Ese smoke comprueba cuatro cosas:

1. `SIMULATION` permite micro-movimiento simulado.
2. `HARDWARE_SAFE_LAB` permite estado/snapshot/parada logica y bloquea movimiento.
3. `HARDWARE_MICRO_LAB` solo acepta micro-movimientos si `TFG_GO2_REAL_MOTION_ENABLE=1`; por defecto queda bloqueado.
4. `HARDWARE_FULL_LAB` tambien puede activarse directamente con `TFG_TARGET_MODE=HARDWARE_FULL_LAB`; arma la ruta de navegacion en modo auditado sin enviar hardware si el transporte sigue en `audit_log`. Nunca arma el brazo D1.
5. En `HARDWARE_FULL_LAB`, el movimiento base real sigue requiriendo confirmacion humana aunque la orden sea corta y este dentro de los limites de simulacion. El perfil completo no elimina la supervision: solo habilita la ruta final para sesiones controladas.

Los perfiles directos (`TFG_TARGET_MODE=HARDWARE_MICRO_LAB`, `HARDWARE_MAPPED_LAB` y `HARDWARE_FULL_LAB`) son atajos para sesiones avanzadas de la base. Siguen pasando por confirmacion humana, `SafetySupervisor`, `TaskManager` y `UnitreeRealRuntime`. `HARDWARE_ARM_LAB` no es un perfil activable: conserva solo un alias historico cerrado para D1.

## Contrato de voz

El gateway acepta una orden humana y devuelve una intencion estructurada antes de ejecutarla. Esta es la frontera que hay que conservar para sim-to-real.

| Capa | Interfaz | Uso |
|---|---|---|
| Preview | `POST /api/preview-command` | transcripcion -> accion, parametros, seguridad, requiere confirmacion |
| Ejecucion | `POST /api/text-command` o audio desde `/demo` | envia la orden al `TaskManager` si la politica la permite |
| Contrato publico | `GET /api/action-contract` | lista acciones, perfiles y ejemplos |
| Plan real | `GET /api/lab-plan` | fases de laboratorio, marcadores y micro-movimientos bloqueados |
| Parada logica | `POST /api/emergency-stop` | detiene la demo, resetea flujo y emite comando de seguridad auditado; no sustituye una parada fisica homologada |

El servicio ROS `SubmitHighLevelCommand` ahora transporta `confirmation_count`
ademas de `auto_confirm`. `auto_confirm=true` equivale a una confirmacion
normal; las acciones de brazo simuladas requieren `confirmation_count=2` y devuelven
`required_confirmations=2` si el cliente intenta ejecutarlas con una sola.

`/api/action-contract` expone para cada accion una matriz completa de perfiles:
`simulation`, `lab_safe`, `lab_micro`, `lab_mapped`, `lab_arm` y
`lab_full`. Esto permite diferenciar una accion ya operativa en Gazebo, una
accion permitida solo en lectura, una accion habilitable como micro-movimiento,
una accion dependiente de mapa real, una accion de D1 solo simulada y una
accion del perfil final supervisado.

En `HARDWARE_SAFE_LAB`, comandos como `avanza 20 centimetros` no deben salir como `unknown`: se reconocen, se muestran como micro-movimiento y se bloquean si no esta activo `TFG_GO2_REAL_MOTION_ENABLE=1`.

## Contratos de movimiento

### Simulacion

En simulacion el movimiento base es real dentro de Gazebo:

| Accion HRI | Contrato ROS usado | Que ocurre |
|---|---|---|
| `move_forward`, `move_backward` | `/cmd_vel` (`geometry_msgs/msg/Twist`) + `/odom` | el adaptador publica velocidades acotadas y mide distancia |
| `turn_left`, `turn_right` | `/cmd_vel` + `/odom` | giro acotado por yaw/odometria |
| `go_to_pose`, `return_home` | Nav2 `NavigateToPose` | se envia objetivo al action server de Nav2 |
| `patrol_route`, `patrol_hazardous_zones` | secuencia Nav2 | waypoints con cancelacion/preempcion |
| `stop` | `/cmd_vel` cero | parada directa de simulacion |

Estos contratos viven en Gazebo/Nav2 y no se deben trasladar automaticamente al
Go2 real. La apariencia Go2 no altera el hecho de que la planta es diferencial.
Sirven para probar parser, TaskManager, seguridad, RViz, rosbag y flujo HRI, no
dinamica cuadrupeda ni hardware.

### Go2 real

En el Go2 real la interfaz de movimiento queda separada en dos niveles. Lo observado en laboratorio fue un grafo con canales de alto nivel de Unitree, por ejemplo:

```text
/api/sport/request
/api/sport/response
/api/motion_switcher/request
/api/motion_switcher/response
/sportmodestate
/lf/sportmodestate
/lowstate
/lf/lowstate
/wirelesscontroller
```

Interpretacion correcta:

- `sport/request` y `motion_switcher/request` son **candidatos de control**, no se publican directamente desde el gateway.
- `sportmodestate`, `lowstate` y equivalentes `lf/*` son **lectura/estado**.
- El mando fisico/vendor controller sigue siendo la forma manual segura para primera prueba de movimiento.
- RViz no mueve el robot por si mismo; solo visualiza. El boton "2D Nav Goal" solo seria movimiento real si existe Nav2 real, mapa, TF, costmaps y adaptador activo.
- `rqt` sirve para inspeccionar grafo/topicos/servicios. No se debe usar para publicar movimiento real salvo prueba guiada por supervisor.

La clase `UnitreeRealRuntime` ya es el punto de inyeccion real. Por defecto usa transporte `audit_log`: acepta la orden, registra un JSONL en `var/go2_real_commands/commands.jsonl` y no envia hardware. Para publicar hacia ROS se requiere `TFG_GO2_COMMAND_TRANSPORT=ros2_topic`, flags del perfil real, `TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1`, un `TFG_GO2_GATE_REPORT_PATH` completo y una capa puente revisada con revision tecnica. El runtime solo publica envelopes JSON sobre `/tfg/go2/high_level_command`; nunca publica directamente sobre `/api/sport/request`, `/arm_Command` u otros topics vendor.

## Contratos de vision

### Simulacion

Los mocks usan tipos ROS estandar para que luego se puedan sustituir:

| Mock | Topic/tipo | Futuro real |
|---|---|---|
| Camara externa mock | `sensor_msgs/msg/Image` | camara externa fija D455 primaria si publica ROS |
| Camara frontal mock | `sensor_msgs/msg/Image` | camara Go2/relay solo para diagnostico |
| ArUco mock | marcador semantico + estado HRI | OpenCV ArUco con imagen real y TF |
| Estado semantico | `/api/environment` | actualizacion desde analizador visual real |

La diferencia operativa es importante:

- `ve al punto 32`: destino ya conocido en mapa.
- `busca el punto amarillo`: tarea perceptiva; primero hay que detectar objetivo y convertirlo en destino.
- `acercate al ArUco 23`: requiere detectar marcador, estimar pose, transformar a `map` y validar geofence.

### Go2 real sin vision inteligente

Sin YOLO ni percepcion avanzada del otro TFG, lo realista para la primera fase
de laboratorio es:

| Operacion | Estado | Condicion |
|---|---|---|
| Ver camara externa primaria | permitido | D455, `CameraInfo` y calibracion privada valida/fresca/hasheada |
| Ver camara frontal Go2 | permitido | bridge/RViz diagnostico; no alimenta YOLO26 primario |
| Guardar snapshot | permitido | topic o SDK de video accesible |
| Ver lidar/cloud/estado | permitido | autoridad local de obstaculos/seguridad; sin asociacion con bbox externa |
| Grabar rosbag | permitido | solo topicos existentes |
| Detectar ArUco | preparado | imagen `sensor_msgs/Image`, calibracion y `camera_info` suficientes |
| Ir hacia marcador | bloqueado | falta pose visual validada, geofence y movimiento real |
| Buscar objeto por color/texto | mock | falta detector real |

Los marcadores fisicos preparados son:

| ID | Etiqueta | Uso inicial | Uso futuro |
|---|---|---|---|
| 23 | `TFG-23 INSPECCION` | detectar/ver/snapshot | inspeccion con distancia de seguridad |
| 32 | `TFG-32 CHECKPOINT` | referencia manual | destino con mapa real |
| 40 | `TFG-40 RIESGO` | etiqueta de riesgo | inspeccion de zona peligrosa |

## Contratos de brazo D1-T

### Simulacion

El brazo D1-T se representa mediante un mock visible en Gazebo/RViz construido
con mallas oficiales Z1. Es una aproximacion de presentacion porque no se ha
confirmado un CAD o URDF publico D1-T:

| Accion | Topic/tipo mock | Uso |
|---|---|---|
| `arm_ready`, `arm_stow` | estado visual + `sensor_msgs/msg/JointState` | mostrar contrato de postura |
| `gripper_open`, `gripper_close` | estado mock | contrato de pinza |
| `pick_marker_object` | Nav2 + estado mock de agarre | flujo compuesto de navegacion/manipulacion |

Esta capa solo valida estados y secuencias HRI. No valida la cinematica,
dinamica, envolvente de colision, fuerza, carga o precision de D1-T.

### Robot real

El Go2 expuso canales relacionados con brazo:

```text
/arm_Command
/arm_Feedback
/api/programming_actuator/request
/api/programming_actuator/response
```

Estos canales son candidatos observados, no una ruta de integracion. La
decision vigente es inequivoca: D1-T no se conecta ni publica hacia Go2 y se
representa solo en Gazebo. `TFG_GO2_REAL_ARM_ENABLE` permanece a `0`; no existe
un procedimiento documentado para activarlo. `pick_marker_object` y todas las
acciones de brazo permanecen bloqueadas en `HARDWARE_*`.

## Operacion manual y grafica

| Herramienta | Sirve para | No debe usarse para |
|---|---|---|
| Panel `/demo` | voz, preview, confirmacion, contrato, parada logica | saltarse safety |
| RViz2 | ver TF, odom, lidar, camaras, marcadores, estado | mover Go2 sin Nav2/adaptador validado |
| Gazebo | simulacion de movimiento y mapa grande | representar garantias fisicas del Go2 real |
| rqt | inspeccionar topics/nodes/services | publicar comandos reales a mano sin validacion |
| CLI `ros2 topic echo/info` | auditoria y evidencia | publicar `/cmd_vel` en hardware |
| rosbag2 | registrar evidencia | controlar robot |
| mando/vendor controller | movimiento real manual inicial | integracion HRI automatizada |

Si se quiere probar movimiento manual real desde software, el camino correcto no es publicar topic a mano, sino crear un adaptador controlado que:

- compruebe `TFG_GO2_REAL_MOTION_ENABLE=1`;
- limite distancia/giro;
- publique solo durante una ventana temporal corta;
- pulse STOP varias veces al terminar;
- grabe rosbag;
- exija confirmacion explicita.

Ese adaptador esta implementado con flags y auditoria. La activacion fisica se hace solo con:

```bash
export TFG_TARGET_MODE=HARDWARE
export TFG_GO2_REAL_MOTION_ENABLE=1
export TFG_GO2_COMMAND_TRANSPORT=audit_log  # por defecto: no publica hardware
```

Para una prueba puente real futura se cambia el transporte a `ros2_topic` solo cuando el bridge host y sus gates esten validados:

```bash
export TFG_GO2_COMMAND_TRANSPORT=ros2_topic
export TFG_GO2_ALLOW_SUPERVISED_PUBLISH=1
export TFG_GO2_GATE_REPORT_PATH="$PWD/var/go2_lab_safe/gate_evidence/<sesion>/report_latest.json"
export TFG_GO2_COMMAND_TOPIC=/tfg/go2/high_level_command
```

El informe no activa nada por si mismo. La publicacion exige las cinco
condiciones simultaneas: perfil fisico, transporte `ros2_topic`, flag
supervisado, informe con todos los gates en `PASS` y topic bridge fijo.

## Checklist de primera sesion de laboratorio

### 1. Antes de mover nada

```bash
cd ~/TFG/TFG
./scripts/update_host_repos.sh
./scripts/prepare_go2_lab_safe_assets.sh --open
./scripts/go2_lab_static_readiness.sh --interface "$TFG_GO2_INTERFACE"
```

El nuevo script genera logs en:

```text
var/go2_lab_safe/static_readiness_YYYYMMDD-HHMMSS/
```

No publica movimiento. Comprueba red, CycloneDDS, topics, nodos, TF/camara/estado visibles y deja una lista de canales candidatos que **no** se usan.

### 2. Voz segura

```bash
./scripts/run_go2_lab_safe_voice.sh --backend whisper --interface "$TFG_GO2_INTERFACE"
```

Frases para demostrar:

```text
robot, estado
robot, saca una foto
robot para
robot, avanza 20 centimetros
robot, gira izquierda 15 grados
robot, ve al punto 32
robot, busca el punto amarillo
robot, prepara brazo
```

Resultado esperado:

- estado/foto/parada logica: permitidos como lectura o flujo seguro;
- micro-movimientos: reconocidos; bloqueados por defecto y habilitables solo con `TFG_GO2_REAL_MOTION_ENABLE=1`;
- rutas grandes, busqueda visual y brazo: bloqueados hasta fase futura.

### 3. Evidencia

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 topic list | tee var/go2_lab_safe/topics-confirmed.txt
ros2 node list | tee var/go2_lab_safe/nodes-confirmed.txt
```

Graba solo topicos que existan. La captura normal usa la D455 orbital primaria:

```bash
./scripts/rosbag_record.sh --label go2-readonly /tf /tf_static /sportmodestate /lf/sportmodestate /lowstate /lf/lowstate /utlidar/robot_odom /tfg/orbital/color/image_raw /tfg/orbital/aligned_depth_to_color/image_raw /tfg/orbital/color/camera_info /tfg/perception/detections /tfg/perception/health
```

`/frontvideostream` y `/go2/front_camera/image_raw` se anaden solo en una sesion
de diagnostico onboard justificada. No se mezclan sus bbox con el depth orbital
ni con el LaserScan del Go2.

## Como explicarlo a revision tecnica

Frase corta:

```text
**Historial superado.** La demo de simulacion ejecuta movimiento en Gazebo/Nav2. El Go2 fisico conserva lectura segura por defecto y rutas de base gated; D1 se demuestra solo en Gazebo y no dispone de ruta de hardware.
```

Puntos tecnicos:

- La logica HRI es la misma, cambia el runtime por `TFG_TARGET_MODE`.
- Los mocks usan mensajes ROS estandar para sustitucion gradual.
- El Go2 tiene APIs de alto nivel observables, pero publicar en ellas requiere contrato validado.
- El brazo D1-T no se mueve en Go2; su aproximacion visual Z1 se demuestra solo
  en Gazebo.
- Vision avanzada queda fuera hasta disponer de detector; por ahora se usa camara, snapshot, lidar, rosbag y ArUco simple.
- Los micro-movimientos estan implementados como contrato auditado y se activan solo con flag presencial.

## Frontera de responsabilidad

No se debe prometer navegacion real por el laboratorio hasta tener mapa,
geofence fisico y canal de parada validados. Lo que si se puede prometer de
forma realista en la primera fase es:

- host Ubuntu preparado;
- CycloneDDS y red Go2 auditables;
- camara/estado/TF/topicos inspeccionables si el robot los exporta;
- voz funcionando con contrato comun;
- movimiento real bloqueado por defecto;
- micro-movimiento listo para activarse con flag y transporte auditado cuando el supervisor lo autorice;
- migracion sim-to-real estructurada, no improvisada.

Para comprobar que la presentacion no ha modificado la frontera:

```bash
./.venv/bin/python -m pytest -q \
  tests/test_go2_visual_simulation_profile.py \
  tests/test_gazebo_d1_visual_arm_contract.py
./scripts/smoke_tfg_control_center_graphical.sh
```

La segunda orden es una prueba visual en Ubuntu con `DISPLAY`; no es una prueba
de hardware. Debe mostrar Go2/Z1-D1-T mientras ROS conserva la base diferencial
y el movimiento fisico sigue bloqueado.
## Manifiesto de activacion Go2 real

El runtime fisico no se completa inventando topicos. El contrato estatico:

```text
config/lab/go2_real_adapter_contract.json
```

mantiene `publish_control=false`, enumera topicos observados de solo lectura,
canales candidatos pendientes de revision, limites maximos futuros y cinco
gates fisicos obligatorios. Ninguno se marca como validado desde desarrollo
offline.

Ese JSON tambien es la fuente unica de topicos que consume
`scripts/go2_lab_static_readiness.sh`. La sonda no mantiene listas Bash
paralelas: cualquier ampliacion de observabilidad o candidato de control se
declara primero en el manifiesto, se valida y despues se inspecciona siempre en
modo solo lectura.

Validar:

```bash
./scripts/validate_go2_real_adapter_contract.sh
```

El manifiesto tambien se consulta en:

```text
GET /api/go2-real-adapter-contract
```

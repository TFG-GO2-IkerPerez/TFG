# Nav2 y simulacion local

## Alcance

Esta guia aplica a **Ubuntu 22.04 nativo** una vez cerrada la base del host:

- `./scripts/update_host_repos.sh`
- `./scripts/doctor_bootstrap_ready.sh`
- `source ./scripts/source_ros_env.sh`

## 1. Instalar la fase 2 de robotica

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_robotics_tools.sh
```

En una workstation nueva tambien puedes dejar que lo haga el orquestador:

```bash
./scripts/tfg_ubuntu_workstation.sh setup --headless
```

Ese paso instala:

- `navigation2`
- `nav2_bringup`
- `slam_toolbox`
- `aruco_ros`
- `xacro`
- `vision_opencv`
- `gazebo_ros`
- `turtlebot3`
- `turtlebot3_gazebo`
- `turtlebot3_bringup`
- `MoveIt` si el paquete oficial esta disponible

En esta fase, el alcance queda asi:

- `nav2` cubre planificacion y ejecucion de rutas entre dos puntos siempre que exista mapa del entorno
- la percepcion simplificada se apoya en marcadores visuales tipo `Aruco`, con `aruco_ros` como base disponible en el host
- `MoveIt` queda reservado para funciones basicas de posicionamiento y agarre del brazo
- `TFG ArUco Camera` abre una prueba grafica con `usb_cam`, `aruco_ros single` y `rqt_image_view` en escritorio Ubuntu local
- `TFG ArUco ROS Topic` aplica ArUco a una imagen ROS ya publicada, util cuando la camara venga del robot o de otro nodo
- `TFG Go2 Camera View` busca un topico `sensor_msgs/msg/Image` del Go2 y lo abre con `rqt_image_view`

## 2. Validar la fase 2

```bash
cd ~/TFG/TFG
./scripts/doctor_ubuntu_robotics_tools.sh
```

Validacion agrupada:

```bash
./scripts/tfg_ubuntu_workstation.sh validate
```

La salida debe dejar visibles al menos:

- `nav2_bringup`
- `slam_toolbox`
- `turtlebot3_gazebo`
- `turtlebot3_description`
- `gazebo_ros`

## 3. Cerrar primero la GUI local

Este paso se hace **en escritorio Ubuntu**, no por SSH:

```bash
cd ~/TFG/TFG
./scripts/smoke_ubuntu_gui_local.sh --timeout 8
```

Ese smoke:

- comprueba `glxinfo -B`
- arranca `rviz2`
- arranca `gazebo` o `gz sim`
- guarda logs en `var/graphics_smoke/`

## 4. Smoke local de Nav2 sin GUI

Para una sola maquina, el launcher fuerza `ROS_LOCALHOST_ONLY=1` por defecto.

```bash
cd ~/TFG/TFG
./scripts/smoke_nav2_sim.sh --robot-profile go2_visual
```

Eso levanta el perfil Go2 visual con Nav2 en modo `headless`, sin abrir RViz. El
brazo Z1 se carga solo como proxy D1-T visual y simulado. Para probar el
fallback explicito TurtleBot3 usa `--robot-profile turtlebot_legacy`.
El launcher guarda su salida en `var/nav2_logs/`. Ademas del estado de Nav2,
el smoke comprueba desplazamiento fisico real por la cadena
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe` y lee la pose resultante
mediante el servicio Gazebo `GetEntityState`; siempre publica velocidad cero al
terminar.
Para que el smoke sea reproducible en una maquina aislada, el launcher usa
modelos locales de Gazebo clasico y evita depender de la base remota de modelos.
En la variante sin `--slam`, el launcher publica automaticamente una pose inicial
coherente con la pose de spawn del robot para que `amcl` pueda arrancar.

Si quieres un smoke acotado y autocerrado:

```bash
./scripts/smoke_nav2_sim.sh --timeout 45
```

Smoke agrupado sin GUI:

```bash
./scripts/tfg_ubuntu_workstation.sh smoke --headless
```

La pasada agrupada incluye ademas el banco integrado de voz: arranca el gateway, ejecuta movimiento medido, navegacion/patrulla y recogida mock, y limpia la escena al terminar.

Si quieres arrancar la variante con `slam_toolbox`:

```bash
./scripts/smoke_nav2_sim.sh --slam
```

## 5. Smoke local de Nav2 con GUI

En escritorio Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/smoke_nav2_sim.sh --gui
```

Valores utiles:

- modelo por defecto: `waffle`
- cambio de modelo:

```bash
./scripts/smoke_nav2_sim.sh --gui --model burger
```

## 6. Banco de voz y navegacion visible

Para la demostracion funcional del TFG no se usa un visor vacio ni un panel web aislado. El launcher integrado abre el sistema completo:

```bash
cd ~/TFG/TFG
TFG_SUDO_PASSWORD='<password sudo>' ./scripts/configure_ros_sim_network.sh --auto
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic
```

`go2_visual` es el perfil por defecto aunque se omita la opcion. Usa mallas
oficiales Unitree Go2 vendorizadas para Gazebo/RViz. La apariencia no sustituye
la planta validada: Nav2, odometria, laser y colisiones siguen sobre una base
diferencial oculta, con ruedas no visibles y la cadena
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe`. Las patas visibles son
enlaces dinamicos ligeros, sin colision ni gravedad, fijados a la base; no
impulsan el robot ni validan dinamica cuadrupeda.

El launcher controla el orden de arranque: Gazebo factory, Go2 visual sobre la
base diferencial oculta, escenario semantico, `robot_state_publisher` sin
namespace para exponer `base_link`, pose inicial para activar AMCL, Nav2,
adaptador HRI, RViz2/Gazebo GUI y gateway de voz. Los clientes graficos se abren
despues de validar el backend para no ralentizar el spawn en equipos que
renderizan por CPU. Carga:

- mundo Gazebo base: `config/gazebo/tfg_semantic_lab.world`, con suelo e iluminacion locales sin geometria externa oculta;
- escenario Gazebo: `config/gazebo/tfg_demo_stations.sdf`, generado por `tools/sim_world_generator.py`, con zonas semanticas, props, objetos interactuables, perimetro del geofence y un obstaculo de recovery aislado en `lab_semantic`;
- mapa semantico regenerable: `config/maps/tfg_semantic_demo.yaml` y `config/maps/tfg_semantic_demo.pgm`;
- metadata del mapa: `config/maps/tfg_semantic_demo_metadata.json`, con nombres largos, codigos cortos y coordenadas;
- vista RViz2: `config/rviz/voice_nav2_sim_demo.rviz`;
- fallback RViz software: `config/rviz/voice_nav2_sim_demo_software.rviz`, seleccionado automaticamente con `llvmpipe`;
- movimiento simulado de la base diferencial oculta en Gazebo mediante
  `/cmd_vel` y Nav2;
- topics visuales de interfaces futuras: `/tfg/sim_demo/scene`, `/tfg/sim_demo/arm_mock`, `/tfg/sim_demo/d1_mock/joint_states`, `/tfg/sim_demo/front_camera/image_raw` y `/tfg/sim_demo/external_camera/image_raw`.

Ambos topics de camara mock se cargan visibles en RViz. En equipos sin aceleracion, el perfil software quita solo `Map` y `Costmap` raster para evitar el warning GLSL de `llvmpipe`; Gazebo y los marcadores/TF/trayectoria siguen mostrando la actuacion.

RViz muestra etiquetas cortas para que la vista no se sature: `Z23`, `A1`, `BAT`, `SAFE`, `HAZ-5`, `LAB`, `P32`, `Y40` y codigos `OBS-*` para obstaculos cuando el escenario los incluye. La descripcion larga queda en `/api/environment` y en la metadata generada; no debe duplicarse toda como texto flotante porque tapa el mapa.

El preflight de la base diferencial acepta la demo cuando ROS ve publisher en
`/odom` y subscriber en `/cmd_vel_safe` (la planta solo escucha la salida
filtrada del collision monitor), y espera ademas a que el monitor publique
`/cmd_vel_safe`. Esto evita falsos fallos de arranque en equipos lentos donde
`ros2 topic echo --once /odom` tarda mas que el discovery DDS aunque Gazebo ya
haya cargado el plugin diferencial.

Las estaciones visuales permiten ordenar por voz destinos comprensibles:

```text
robot, ve a la zona de inspeccion
robot, patrulla ruta de inspeccion
robot, patrulla las zonas peligrosas
robot, inspecciona el vertido peligroso
robot, ve a la estacion de carga
robot, ve al punto 32
robot, busca el punto amarillo
robot, explora el laboratorio
robot, aborta emergencia a zona segura
robot, vuelve al origen
```

La camara orbital externa y la camara frontal Go2 son mocks ROS declarados como
tales; la orbital es primaria y la frontal solo auxiliar/diagnostica. El brazo
es una aproximacion visual hecha con mallas oficiales Unitree Z1 para
representar D1-T solo en simulacion, porque no se ha confirmado un CAD o URDF
publico D1-T. No valida cinematica ni dinamica D1-T y no se sustituira por un
actuador del Go2 en este proyecto. El objetivo es validar el contrato HRI y la
integracion con navegacion diferencial simulada.

### Seleccion y comprobacion visual del perfil

Ejecuta solo uno de estos lanzamientos cada vez:

```bash
cd ~/TFG/TFG

# Perfil por defecto Go2, explicito para registrar la seleccion.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile go2_visual --scenario lab_semantic

# Fallback TurtleBot anterior.
./scripts/run_voice_nav2_demo.sh --backend whisper --robot-profile turtlebot_legacy --scenario lab_semantic
```

Con `go2_visual`, comprueba en Gazebo y RViz que aparece la carroceria Go2 con
cuatro patas y el brazo visual, que no se ven ruedas y que al navegar cambian
`/odom` y TF sin animar una marcha cuadrupeda. Con `turtlebot_legacy`, comprueba
que reaparece TurtleBot sin cambiar mapa, Nav2 ni la politica de colisiones.

Pruebas automatizadas y smoke grafico:

```bash
./.venv/bin/python -m pytest -q \
  tests/test_go2_visual_simulation_profile.py \
  tests/test_gazebo_d1_visual_arm_contract.py
./scripts/smoke_tfg_control_center_graphical.sh
```

El smoke grafico debe ejecutarse desde una sesion Ubuntu con `DISPLAY`
utilizable. Estas pruebas validan composicion visual y contratos ROS/SDF; no
validan dinamica cuadrupeda, cinematica D1-T ni hardware real. El launcher
fuerza `SIMULATION` y mantiene a `0` los flags de movimiento, navegacion y brazo
reales: seleccionar un perfil visual nunca habilita movimiento fisico.

El mapa semantico generado se versiona para auditar etiquetas, objetos y limites y es el mapa oficial de la demo. `run_voice_nav2_demo.sh` carga `tfg_semantic_lab.world` y `tfg_semantic_demo.yaml` por defecto: el SDF, el mapa, el `SafetySupervisor` y el adaptador usan un unico catalogo de coordenadas/geofence. En `lab_semantic` se dejan libres los corredores centrales para que voz, objetos y recorridos guiados validen HRI y Nav2 sin paredes inertes. Los pasillos estrechos, columnas y recovery quedan en `lab_obstacles` y `lab_stress`.

El generador ya soporta escenarios versionados para pruebas diferentes sin abrir
el editor grafico de Gazebo:

| Escenario | Uso |
|---|---|
| `lab_basic` | explicacion inicial, mapa claro, pocas piezas |
| `lab_semantic` | demo principal abierta con estaciones, objetos y rutas guiadas |
| `lab_obstacles` | pasillos, columnas, esquina ciega y costmaps |
| `lab_interaction` | botella, pelota, caja, boton y ArUco mock |
| `lab_discovery` | laboratorio de interior abierto con perimetro fisico para AMCL; al menos 7 objetos cercanos generados por semilla e inventario inicial controlado |
| `lab_office` | oficina navegable con mobiliario, estaciones y todos los objetos HRI del catalogo estable |
| `lab_stress` | escenario completo para recovery, geofence y saturacion |

Ejemplo:

```bash
python3 tools/sim_world_generator.py --list-scenarios
python3 tools/sim_world_generator.py --scenario lab_interaction --sdf /tmp/lab_interaction.sdf --map-dir /tmp/lab_interaction_maps
python3 tools/preview_lab_discovery_inventory.py --seed 42 --min-objects 8 --max-objects 8
scripts/render_lab_discovery_map_preview.sh --seed 42 --min-objects 8 --max-objects 8
```

`lab_discovery` es el perfil que replica el uso previsto en laboratorio real:
zona libre, sin paredes internas, objetos colocados alrededor del robot e
inventario inicial inmediato controlado por escenario/semilla. A diferencia de
los escenarios con estaciones fijas, el robot se spawnea en el centro del
laboratorio simulado (`x=0.0`, `y=0.0`, `yaw=0.0`). La observacion orbital es
estatica; solo se solicita un barrido LiDAR explicito y acotado si se pierde
cobertura o validacion horizontal. En simulacion el inventario procede de
verdad controlada por semilla (`TFG_DISCOVERY_SEED`,
`TFG_DISCOVERY_MIN_OBJECTS`, `TFG_DISCOVERY_MAX_OBJECTS`); en robot real esa
misma salida debe sustituirse por observacion orbital externa, fiduciales, YOLO26 y
distancia validada por lidar/depth, manteniendo el mismo contrato HRI.

El catalogo de objetos identificables de `lab_discovery` incluye pelota,
botella, caja, boton, cono de baliza, mochila portable, silla, taza y persona.
Estas clases adicionales viven solo en `lab_discovery` (no se inyectan en los
escenarios con rutas Nav2 afinadas). Sus affordances son conservadoras:
aproximarse, fotografiar e inspeccionar cuando existe objetivo seguro; mochila y
taza solo admiten sujecion con D1 simulado validado; persona es una entidad social y de
seguridad: admite aproximacion a distancia social, no habilita contacto y exige
permiso antes de cualquier captura dirigida. Empujar queda limitado a objetos
robustos como la pelota y sigue pasando por el supervisor.

Cuando `ROS_LOCALHOST_ONLY=1`, `run_voice_nav2_demo.sh` genera una configuracion
CycloneDDS local con `MaxAutoParticipantIndex=512` y traduce la ruta para el
gateway Docker (`/workspace/...`). Esto evita saturacion de participant indexes
en sesiones con Gazebo, Nav2, RViz2, gateway y varios nodos de mock/percepcion
en la misma maquina.

Para regenerar mundo y mapa:

```bash
./scripts/generate_tfg_semantic_world.sh
./scripts/smoke_tfg_semantic_world.sh
```

En escritorio, esos pasos se ejecutan desde el icono `V2 14 Regenerar mundo y mapa`, instalado directamente en el escritorio Ubuntu.

Tambien quedan preparados dos nodos opcionales, no lanzados por defecto:

- `active_exploration_node`: algoritmo Frontier-Based Exploration sobre `/map` y cliente Nav2 `NavigateToPose`;
- `circuit_analyzer_node`: analizador visual de camara mock que puede registrar zonas mediante `/api/update-environment`.

No se activan en la demo principal porque requieren SLAM/mapa y TF de camara consistentes. La ruta demostrable hoy sigue siendo Nav2 estable sobre mapa conocido mas mocks ROS explicitos.

### Hardening de seguridad en simulacion

El adaptador HRI aplica una capa defensiva antes de publicar comandos manuales:

- `geofence` rectangular en coordenadas de mapa para bloquear objetivos fuera del area permitida;
- parada logica si la odometria sale del limite virtual;
- `velocity clamp` conservador antes de publicar `/cmd_vel`; no representa ni
  valida estabilidad cuadrupeda del Go2 con brazo;
- preempcion de objetivos Nav2 incompatibles;
- `emergency_abort_to_safe_zone`, que cancela colas, publica STOP y planifica a zona segura.
- parada extrema directa con `/api/emergency-stop` y `scripts/emergency_stop_sim.sh`, que usa la accion `stop` y no inicia una ruta nueva.

La velocidad de Nav2 se mantiene controlada por sus parametros oficiales y,
ademas, por una capa de seguridad de canal YA IMPLEMENTADA: toda velocidad
(Nav2 y movimientos manuales) pasa por
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe`, y la base diferencial
oculta solo se suscribe a `/cmd_vel_safe`, de modo que sin el monitor no hay
movimiento (fail-closed). El mismo contrato se conserva en
`go2_visual/model.sdf` y en el fallback `config/gazebo/waffle_tfg.model`. Un
filtro keepout de costmap replica ademas el geofence del SafetySupervisor dentro
de Nav2: un `NavigateToPose` directo fuera del area segura es rechazado por
Nav2. Se verifica con `scripts/smoke_nav2_safety_layers.sh`,
`tests/test_nav2_safety_config.py` y
`tests/test_go2_visual_simulation_profile.py`.

Validacion no grafica del mismo contrato:

```bash
./scripts/smoke_voice_nav2_motion.sh
./scripts/smoke_voice_nav2_contract.sh
./scripts/smoke_voice_nav2_action_catalog.sh
./scripts/smoke_voice_nav2_stress.sh
./scripts/smoke_tfg_semantic_world.sh
```

El primer smoke exige un desplazamiento bidimensional entre `0.40` y `0.70 m` en `/odom` para la orden de medio metro. El adaptador detiene avances y giros por feedback odometrico con timeout de seguridad, no por velocidad de renderizado. El segundo exige camaras/brazo/escenario vivos, mide una navegacion nombrada, preempta una patrulla con retorno medido a zona segura y completa una aproximacion Nav2 con recogida ArUco/D1 mock. El tercero audita todas las acciones permitidas del contrato HRI y restablece zona segura antes de percepcion mock. El cuarto estresa geofence, abort prioritario con retorno medido por `/odom`, rachas de ordenes contradictorias, objetivo realmente inalcanzable y grabacion `rosbag2`. El quinto valida generacion determinista de SDF, mapa, objetos, obstaculos de recovery y perimetro del geofence sin GUI.

El adaptador impide que se ejecuten ordenes incompatibles a la vez: un avance manual o un nuevo objetivo cancela el objetivo Nav2 previo antes de despachar la nueva accion. El launcher deja los procesos desacoplados del terminal, por lo que RViz/Gazebo siguen activos al abrir la interfaz o un smoke desde otra terminal.

Si necesitas cortar una accion durante la demo sin apagar Gazebo/Nav2:

```bash
./scripts/emergency_stop_sim.sh
```

El endpoint del gateway intenta publicar `Twist` cero en `/cmd_vel` y enviar `stop` al orquestador HRI. El script llama a ese endpoint y ademas repite varios pulsos `Twist` cero desde fuera del contenedor dentro de `ROS_DOMAIN_ID=42`. Es un mecanismo de demostracion/simulacion; antes de usarlo como parada hardware real debe mapearse al canal de seguridad validado del Go2/D1 con revision tecnica externa.

Tras cambiar codigo del gateway, reconstruye la imagen una vez:

```bash
./scripts/run_voice_nav2_demo.sh --backend whisper --rebuild-gateway
```

Los arranques siguientes reutilizan la imagen y reducen el tiempo de preparacion.

## 7. Politica DDS para simulacion local

Mientras todo corra en una sola maquina, se admite:

```bash
export ROS_LOCALHOST_ONLY=1
export ROS_DOMAIN_ID=42
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
```

El smoke simple puede usar localhost. El banco integrado de voz usa, por defecto, `ROS_LOCALHOST_ONLY=0` y `ROS_DOMAIN_ID=42`: el dominio aisla la simulacion y la red activa permite que RViz y las sondas lanzadas despues descubran el grafo CycloneDDS. Si UFW esta activo, `configure_ros_sim_network.sh --auto` abre solamente UDP multicast DDS en esa interfaz activa; sin esa regla pueden abrirse procesos sin que RViz los descubra. Antes de pasar a laboratorio o robot:

```bash
unset ROS_LOCALHOST_ONLY
source ./scripts/source_unitree_go2_env.sh
```

Si quieres probar el launcher sin forzarlo:

```bash
./scripts/smoke_nav2_sim.sh --no-localhost-only
```

Y despues ejecutar el preflight DDS de:

- [03_Red_y_robot_real.md](03_Red_y_robot_real.md)

## 8. Parada y limpieza

Para cerrar el banco completo:

```bash
./scripts/stop_voice_nav2_demo.sh
```

El script termina el gateway y los procesos del mundo activo, y fuerza el cierre de procesos residuales de Gazebo si una ejecucion anterior no atendio `SIGTERM`.

Si aparece una ventana de Ubuntu informando de un crash anterior, revisa la **fecha** del reporte antes de asumir que el run actual ha fallado.

## Nota lab_discovery

Para comprobar el inventario sin iniciar ROS ni Gazebo, ejecuta
`./scripts/audit_perception_inventory_contract.sh --generate-lab-discovery --seed 42 --min-objects 8 --max-objects 8 --mode simulation`.
El auditor usa la ruta de intérprete indicada en `PYTHON` o, por defecto,
`.venv/bin/python` del proyecto. Si esa ruta no es ejecutable, usa `python3`
del sistema. La prueba con ocho objetos reproduce el caso de regresión.

El escenario `lab_discovery` representa el uso final previsto: zona abierta sin paredes internas, robot centrado en el origen, objetos cotidianos alrededor e inventario inicial inmediato. La exploracion solo se ofrece como recuperacion explicita si falta cobertura o validacion espacial. Los slots aleatorios mantienen una distancia minima respecto a la pose inicial del robot para no arrancar dentro del radio de parada del `collision_monitor`; los goals de aproximacion se mantienen como puntos de standoff, no como contacto directo con el objeto.

El smoke `scripts/smoke_lab_discovery_hri.sh` valida el ciclo completo: inventario inicial controlado, aclaracion ordinal, navegacion Nav2 a un objeto concreto y recuperacion de cobertura solo cuando la evidencia espacial se invalida. El inventario simulado no acredita coordenadas Z, contacto ni calibracion fisica.

Para revisar el escenario sin lanzar Gazebo se usa `scripts/render_lab_discovery_map_preview.sh`. El script genera un SVG y un resumen JSON con objetos, slots, distancias a la pose inicial, goals de aproximacion y validaciones de clearance/standoff en `var/control_center/evidence/lab_discovery_map/`.

`lab_office` es un escenario de demostracion visual para Nav2, voz y acciones
sobre objetos. Incluye las estaciones del catalogo estable y mobiliario
generado localmente (`OF-MESA1`, `OF-MESA2`, `OF-ARM` y `OF-PANEL`). No es un
entorno fisico ni acredita que un objeto real pueda tocarse o manipularse.

Los escenarios y sus etiquetas se obtienen del registro versionado del
generador (`python3 tools/sim_world_generator.py --list-scenarios`). No se
importan meshes, texturas ni otros activos externos si no existe una licencia
compatible y una procedencia documentada; la demo usa geometria/SDF local
generada por el proyecto.

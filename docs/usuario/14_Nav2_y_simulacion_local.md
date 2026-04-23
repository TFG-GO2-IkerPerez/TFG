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
./scripts/smoke_nav2_sim.sh
```

Eso levanta el ejemplo oficial de `nav2_bringup` con TurtleBot3 en modo `headless`, sin abrir RViz.
El launcher guarda su salida en `var/nav2_logs/`.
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

## 6. Politica DDS para simulacion local

Mientras todo corra en una sola maquina, se admite:

```bash
export ROS_LOCALHOST_ONLY=1
```

Antes de pasar a laboratorio, red real o varias maquinas:

```bash
unset ROS_LOCALHOST_ONLY
```

Si quieres probar el launcher sin forzarlo:

```bash
./scripts/smoke_nav2_sim.sh --no-localhost-only
```

Y despues ejecutar el preflight DDS de:

- [03_Red_y_robot_real.md](03_Red_y_robot_real.md)

## 7. Parada y limpieza

Para cerrar los launchers:

- usa `Ctrl+C` en la terminal que los esta ejecutando
- no arranques varios mundos de Gazebo a la vez

Si aparece una ventana de Ubuntu informando de un crash anterior, revisa la **fecha** del reporte antes de asumir que el run actual ha fallado.

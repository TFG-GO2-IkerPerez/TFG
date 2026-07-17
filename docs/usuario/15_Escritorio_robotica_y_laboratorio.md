# Escritorio de robotica y laboratorio

## Objetivo

Esta fase convierte la Ubuntu nativa en una workstation grafica para ROS2:

- iconos de escritorio para RViz2, Gazebo, Nav2, MoveIt, ArUco, rqt y doctors
- perfil DDS de laboratorio sin `ROS_LOCALHOST_ONLY`
- ejemplos basicos reproducibles de Nav2, MoveIt y ArUco

## 1. Iconos de escritorio

```bash
cd ~/TFG/TFG
./scripts/install_v2_visualizacion_desktop.sh
```

Tambien se instalan desde el orquestador:

```bash
./scripts/tfg_ubuntu_workstation.sh setup --headless
```

Este es el instalador canonico del Centro de Control y de los accesos V2. El
script `install_ubuntu_desktop_launchers.sh` se conserva como compatibilidad para
herramientas ROS individuales, no como entrada principal.

Instala los accesos V2 en el escritorio y en el menu de aplicaciones. Las
entradas relevantes son `V2 00 Centro de Control`, `V2 18 Go2 Lab Voz Segura`,
`V2 19 Go2 Assets laboratorio`, `V2 20 Go2 Lab STOP` y `V2 21 Go2 Static
Readiness`. Los accesos con prefijo `TFG ...` pertenecen al instalador heredado
si se ejecuta expresamente; no forman parte del conjunto V2.

`V2 00 Centro de Control` es la entrada diaria canonica: guarda la ruta del
checkout usado al instalar, comprueba que coincide con el wrapper versionado y
abre el Centro en una terminal visible. Fija `127.0.0.1:8010`, prepara la
cascada semantica `rules -> local_model -> Gemini -> rules_fallback` del
launcher canonico y solicita la simulacion completa por defecto
(`lab_discovery`, voz local, Gazebo, RViz2, Nav2 y gateway HRI). El wrapper fija
`TFG_TARGET_MODE=SIMULATION`: no solicita modo real ni `--dev-reload`. El
preflight y la parada limpia siguen siendo los del launcher canonico. Si se
movio el checkout, reinstala desde la nueva ruta.

El instalador deja los `.desktop` ejecutables e intenta marcarlos como
confiables con GNOME. Si informa de que `gio` no pudo hacerlo, usa click derecho
sobre `V2 00 Centro de Control` y selecciona `Allow Launching` una vez.

Contrato rapido sin iniciar ROS ni simulacion:

```bash
./scripts/smoke_v2_desktop_launchers.sh --installed
```

## 2. Modo laboratorio DDS

Para preparar red real:

```bash
cd ~/TFG/TFG
./scripts/configure_ros_lab_network.sh --auto
source ./scripts/source_ros_lab_env.sh
./scripts/doctor_ros_lab_network.sh
```

Esto genera:

- `~/.config/tfg/cyclonedds-lab.xml`
- `~/.config/tfg/ros_lab.env`

La politica de laboratorio siempre desactiva `ROS_LOCALHOST_ONLY`.

## 3. Ejemplos basicos

Nav2:

```bash
./scripts/smoke_nav2_sim.sh --gui --timeout 20
./scripts/smoke_nav2_sim.sh --slam --timeout 30
```

MoveIt:

```bash
./scripts/smoke_moveit_basic.sh --timeout 30
ros2 run moveit_setup_assistant moveit_setup_assistant
```

ArUco:

```bash
./scripts/smoke_aruco_basic.sh --show-marker
./scripts/smoke_aruco_basic.sh --camera auto --view --timeout 120
./scripts/smoke_aruco_basic.sh --image-topic /image_raw --camera-info-topic /camera_info --view --timeout 120
```

El icono `TFG ArUco Camera` ejecuta ese segundo comando: selecciona la primera camara `/dev/video*`, arranca `usb_cam`, arranca `aruco_ros single` y abre `rqt_image_view` sobre `/image_raw` si estas en escritorio Ubuntu local. Por SSH solo deja log y no abre visor grafico.

El icono `TFG ArUco ROS Topic` usa una imagen ROS ya publicada. Por defecto escucha `/image_raw` y `/camera_info`; puedes cambiarlo con `TFG_ARUCO_IMAGE_TOPIC` y `TFG_ARUCO_CAMERA_INFO_TOPIC`.

La fuente visual primaria del TFG es la RealSense D455 fija del laboratorio bajo
`/tfg/orbital/*`. Los comandos siguientes descubren la camara del Go2 solo para
diagnostico opcional; no alimentan YOLO26 ni generan objetivos de movimiento:

```bash
source ./scripts/source_unitree_go2_env.sh
./scripts/find_go2_camera_topics.sh
./scripts/go2_camera_view.sh
```

Si el Go2 no publica `sensor_msgs/msg/Image` hacia el host, prepara la pila host-only de camara frontal:

```bash
./scripts/bootstrap_go2_camera_host.sh
./scripts/doctor_go2_camera_host.sh
```

Primero identifica la interfaz Ethernet y guardala en
`~/.config/tfg/ros_lab.env`; no se presupone un nombre concreto:

```bash
ip -br link
export TFG_GO2_INTERFACE=eno1  # sustituye eno1 por la interfaz observada
```

Snapshot rapido sin GUI:

```bash
./scripts/go2_front_camera_bridge.sh --interface $TFG_GO2_INTERFACE --once --snapshot ./var/go2_camera/front-camera-latest.jpg
```

RViz local de camara, preparado para escritorio:

```bash
./scripts/go2_front_camera_rviz.sh --interface $TFG_GO2_INTERFACE
```

Ese camino diagnostico usa por defecto el cliente RPC del SDK en el host,
publica `/go2/front_camera/image_raw` y carga una configuracion RViz centrada en
la observabilidad onboard:

- `Front Camera`: `/go2/front_camera/image_raw`
- la D455 primaria no se configura desde este launcher; la inicia
  `run_go2_lab_safe_voice.sh` bajo `/tfg/orbital/*`

RViz integrado para robot + camara:

```bash
./scripts/go2_rviz_observability.sh --interface $TFG_GO2_INTERFACE
```

Ese launcher hace preflight Ethernet, levanta el bridge host-only de camara
frontal diagnostica y abre una configuracion RViz con TF, odom, cloud e imagen
onboard. No sustituye la D455 orbital primaria.

Antes de insistir con RViz o rqt sobre el robot real, ejecuta la sonda:

```bash
./scripts/probe_go2_observability.sh --interface $TFG_GO2_INTERFACE --timeout 4
```

O desde el icono:

- `TFG Go2 Probe`

La sonda separa dos caminos:

- ROS graph por CycloneDDS: `/tf`, `/tf_static`, `odom`, `imu`
- DDS/SDK directo: `sportmodestate`, `lowstate` y video

Si ambos salen sin mensajes, RViz y rqt no tienen aun datos reales del robot que consumir desde el host.

Para abrir las herramientas graficas del robot con el RMW correcto:

```bash
./scripts/go2_rviz_observability.sh
./scripts/go2_rqt_observability.sh
```

Desde el escritorio Ubuntu, el acceso directo equivalente para la sesion RViz completa es:

- `RViz Bueno Camara`

Y para observabilidad completa del robot:

- `TFG Go2 RViz`

Estos launchers usan `source_unitree_go2_ros_graph_env.sh`, que deja `rviz2` y `rqt` en el mismo entorno CycloneDDS del consumidor Go2.

Para voz contra el Go2 real sin mapa, usa el icono:

- `V2 18 Go2 Lab Voz Segura`

Ese launcher entra por `go2_lab_day.sh session`: muestra los requisitos, pide
la confirmacion `SOLO LECTURA`, valida el informe presencial, la interfaz y
telemetria fresca, y solo entonces abre el panel. Fuerza movimiento, Nav2,
brazo y perfil full a `0`, con transporte `audit_log`; nunca arranca el bridge
de comandos.

Antes de usar el icono deben existir `TFG_GO2_INTERFACE` en
`~/.config/tfg/ros_lab.env` y un `gates-report` completo para
`HARDWARE_SAFE_LAB`. El backend por defecto es Whisper local. Gemini, si se
configura en `.env`, queda como recuperacion opcional local-first.

Para cerrar ese modo:

- `V2 20 Go2 Lab STOP`

Si quieres fijar una camara concreta:

```bash
./scripts/smoke_aruco_basic.sh --camera /dev/video0 --view --timeout 120
```

## 4. Antes del robot real

Ejecuta siempre:

```bash
source ./scripts/source_ros_lab_env.sh
./scripts/doctor_ros_lab_network.sh
```

No uses `ROS_LOCALHOST_ONLY=1` con el Go2, el brazo D1 ni equipos externos.

Para cable Ethernet directo con el Go2:

```bash
./scripts/preflight_go2_ethernet.sh --interface <interfaz>
```

El preflight usa `192.168.123.51/24` por defecto para el PC y comprueba `192.168.123.18` y `192.168.123.161`.

Para abrir un terminal ROS2 preparado para Go2 real:

```bash
source ./scripts/source_unitree_go2_env.sh
ros2 topic list
```

Guia completa:

- [17_Go2_Ethernet_descubrimiento.md](17_Go2_Ethernet_descubrimiento.md)

## 5. NVIDIA y GUI local

La deteccion NVIDIA queda preparada por:

```bash
./scripts/bootstrap_ubuntu_nvidia.sh --mode auto-safe
./scripts/doctor_ubuntu_nvidia.sh
```

Politica:

- se usa el driver recomendado por `ubuntu-drivers`;
- no se edita GRUB;
- no se fuerza reinicio;
- si hay `nomodeset`, Secure Boot pendiente, MOK o hardware viejo, el estado queda `WARN/PENDING`;
- la GUI se valida solo en escritorio Ubuntu con `./scripts/tfg_ubuntu_workstation.sh smoke --gui-local`.

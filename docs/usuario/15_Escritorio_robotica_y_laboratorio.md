# Escritorio de robotica y laboratorio

## Objetivo

Esta fase convierte la Ubuntu nativa en una workstation grafica para ROS2:

- aceleracion grafica por KMS/DRI
- iconos de escritorio para RViz2, Gazebo, Nav2, MoveIt, ArUco, rqt y doctors
- perfil DDS de laboratorio sin `ROS_LOCALHOST_ONLY`
- ejemplos basicos reproducibles de Nav2, MoveIt y ArUco

## 1. Aceleracion grafica

Si `glxinfo -B` muestra `llvmpipe`, revisa:

```bash
cd ~/TFG/TFG
./scripts/doctor_ubuntu_graphics_accel.sh
```

La correccion oficial es:

```bash
./scripts/configure_ubuntu_gpu_acceleration.sh --reboot
```

El reinicio es necesario porque quitar `nomodeset` solo surte efecto al arrancar
de nuevo el kernel.

## 2. Iconos de escritorio

```bash
cd ~/TFG/TFG
./scripts/install_ubuntu_desktop_launchers.sh
```

Instala accesos directos en el escritorio y en el menu de aplicaciones:

- TFG ROS Shell
- TFG Doctor
- TFG RViz2
- TFG Gazebo
- TFG Nav2 GUI
- TFG Nav2 SLAM
- TFG MoveIt Setup
- TFG MoveIt Panda
- TFG rqt
- TFG ArUco Markers
- TFG ArUco Camera
- TFG Lab DDS

## 3. Modo laboratorio DDS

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

## 4. Ejemplos basicos

Nav2:

```bash
./scripts/smoke_nav2_sim.sh --gui --timeout 20
./scripts/smoke_nav2_sim.sh --slam --timeout 30
```

MoveIt:

```bash
./scripts/smoke_moveit_basic.sh --timeout 30
moveit_setup_assistant
```

ArUco:

```bash
./scripts/smoke_aruco_basic.sh --show-marker
./scripts/smoke_aruco_basic.sh --camera /dev/video0 --timeout 60
```

## 5. Antes del robot real

Ejecuta siempre:

```bash
source ./scripts/source_ros_lab_env.sh
./scripts/doctor_ros_lab_network.sh
```

No uses `ROS_LOCALHOST_ONLY=1` con el Go2, el brazo D1 ni equipos externos.

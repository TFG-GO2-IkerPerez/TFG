# Escritorio de robotica y laboratorio

## Objetivo

Esta fase convierte la Ubuntu nativa en una workstation grafica para ROS2:

- iconos de escritorio para RViz2, Gazebo, Nav2, MoveIt, ArUco, rqt y doctors
- perfil DDS de laboratorio sin `ROS_LOCALHOST_ONLY`
- ejemplos basicos reproducibles de Nav2, MoveIt y ArUco

## 1. Iconos de escritorio

```bash
cd ~/TFG/TFG
./scripts/install_ubuntu_desktop_launchers.sh
```

Tambien se instalan desde el orquestador:

```bash
./scripts/tfg_ubuntu_workstation.sh setup --headless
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
- TFG Go2 Ethernet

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
./scripts/smoke_aruco_basic.sh --camera /dev/video0 --timeout 60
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
./scripts/preflight_go2_ethernet.sh --interface <interfaz> --host-cidr <ip-pc/cidr> --robot-ip <ip-go2>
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

# ROS2, Gazebo y rosbag en Ubuntu nativo

## Alcance

Esta guia aplica a una **Ubuntu 22.04 nativa ya preparada** con:

- `tfg-cold-ssh.sh` ejecutado,
- `tfg-cold-start-v2.sh` completado,
- repos ya clonados en `~/TFG`.

La GUI oficial se usa **localmente en Ubuntu**.

## 1. Abrir una shell ROS correcta

```bash
cd ~/TFG/TFG
source ./scripts/source_ros_env.sh
```

Para smoke local en una sola maquina, especialmente por SSH o sin robot real:

```bash
export ROS_LOCALHOST_ONLY=1
```

Comprobacion rapida:

```bash
command -v ros2
command -v rviz2
command -v gz
command -v gazebo
ros2 bag --help
```

## 2. Validar el host antes de trabajar

```bash
./scripts/update_host_repos.sh
./scripts/doctor_bootstrap_ready.sh
```

Si quieres incluir tambien la pasada mock:

```bash
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## 3. Lanzar GUI local

En una sesion grafica local de Ubuntu:

```bash
glxinfo -B
rviz2
gz sim
gazebo
```

Para revisar solo la capa visual:

```bash
./scripts/doctor_ros_graphics.sh
```

## 4. Grabar con `rosbag2`

### Grabar topicos concretos

```bash
./scripts/rosbag_record.sh --label chatter /chatter
```

### Grabar todo

```bash
./scripts/rosbag_record.sh --label full-run --all
```

Las bags quedan en:

```text
var/rosbags/<timestamp>-<label>
```

## 5. Inspeccionar y reproducir una bag

```bash
./scripts/rosbag_info.sh var/rosbags/<bag>
./scripts/rosbag_play.sh var/rosbags/<bag>
```

## 6. Smoke sin robot real

Para este smoke local usa `ROS_LOCALHOST_ONLY=1`. Antes de pasar a red real o laboratorio:

```bash
unset ROS_LOCALHOST_ONLY
```

Terminal 1:

```bash
source ./scripts/source_ros_env.sh
export ROS_LOCALHOST_ONLY=1
ros2 run demo_nodes_cpp talker
```

Terminal 2:

```bash
source ./scripts/source_ros_env.sh
export ROS_LOCALHOST_ONLY=1
./scripts/rosbag_record.sh --label chatter /chatter
```

Terminal 3:

```bash
source ./scripts/source_ros_env.sh
export ROS_LOCALHOST_ONLY=1
ros2 run demo_nodes_py listener
```

## 7. Evidencias utiles

- bundle de auditoria:
  - `var/diagnostics/bundles/latest.zip`
- resumen del doctor:
  - `var/host_audit/latest/doctor_bootstrap_ready_summary.txt`
  - `var/host_audit/latest/doctor_bootstrap_ready_summary.json`
- bags:
  - `var/rosbags/`

## 8. Lo que no cubre esta guia

Esta guia no cierra aun:

- `nav2`
- `MoveIt`
- marcadores `Aruco`
- DDS final de laboratorio
- robot real
- HRI completa con voz y hardware

Esas piezas forman la fase siguiente del stack.

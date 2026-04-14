# 01. Entorno Ubuntu + ROS 2 + Unitree

## Objetivo

Separar con claridad el entorno de desarrollo ya preparado en WSL2 del entorno final que tendras que validar con Unitree real.

## Cuando aplica

- si vas a seguir desarrollando hoy en WSL2
- si vas a pasar manana a laboratorio
- si preparas luego Ubuntu nativo para ROS 2 Humble + Unitree

## Estado actual ya preparado por mi

- Ubuntu disponible: `Ubuntu 24.04.4 LTS`
- usuario Linux activo: `tfg`
- modo WSL detectado: `WSL2`
- raiz Linux organizada: `~/TFG`
- copia nativa del repo: `~/TFG/repo`
- ROS instalado en WSL: `ROS 2 Jazzy`
- workspace WSL compilado y validado
- Unitree descargado en `~/TFG/downloads/unitree`

## Regla importante para no perder tiempo

En este WSL actual:

- `Ubuntu 24.04` usa `ROS 2 Jazzy` por `apt`
- `ROS 2 Humble` no se instala por `apt` en `24.04`

Si quieres `Humble`, necesitas un entorno `Ubuntu 22.04`.

## Pasos que ya no tienes que hacer

1. Instalar Ubuntu WSL2.
2. Crear el usuario `tfg`.
3. Preparar `~/TFG`.
4. Instalar ROS 2 Jazzy en WSL para desarrollo.
5. Crear `.venv`, compilar el workspace y validar el stack mock.

## Pasos que sigues teniendo que hacer tu para el entorno final

1. Decidir si la demo final con robot real se hara desde este WSL2 o desde Ubuntu nativo.
2. Si quieres la matriz recomendada para hardware real, preparar `Ubuntu 22.04 + ROS 2 Humble`.
3. Validar en ese entorno final:
   - `unitree_sdk2`
   - `unitree_sdk2_python`
   - `unitree_ros2`
4. Confirmar firmware, modo de control y red exacta de `Go2W + D1`.

## Entorno final recomendado para hardware real

```bash
sudo apt update
sudo apt install -y \
  python3-colcon-common-extensions \
  python3-venv \
  python3-pip \
  build-essential \
  cmake \
  git \
  ros-humble-rosbag2
sudo rosdep init
rosdep update
python3 -m venv ~/tfg_venv
source ~/tfg_venv/bin/activate
mkdir -p ~/tfg_ws/src
cd ~/tfg_ws/src
git clone https://github.com/unitreerobotics/unitree_sdk2.git
git clone https://github.com/unitreerobotics/unitree_ros2.git
git clone https://github.com/unitreerobotics/unitree_sdk2_python.git
```

## Que si puedes usar ya hoy en WSL2

```bash
cd ~/TFG/repo
./scripts/bootstrap_dev.sh
./scripts/validate_repo.sh
./scripts/smoke_gateway.sh
./scripts/smoke_ros_orchestrator_wsl.sh
./scripts/smoke_http_ros_bridge_wsl.sh
```

## Validacion esperada

- WSL2 te sirve para desarrollo, UI, ASR, gateway y orquestacion
- el paso a robot real queda limitado a compatibilidad Unitree y red de laboratorio

## Bloqueos

- hardware real no disponible en esta sesion
- la validacion final de Unitree sigue pendiente de laboratorio

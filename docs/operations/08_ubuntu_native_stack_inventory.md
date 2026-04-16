# Ubuntu native stack inventory

## Fecha de corte

Inventario revisado el **2026-04-16** para un host Ubuntu 22.04 nativo vacio.

## Objetivo

Dejar por escrito todo lo que necesita una maquina Ubuntu 22.04 limpia para poner en marcha el TFG sin depender de memoria, prueba y error o capturas sueltas.

## 1. Paquetes base del host

El bootstrap nativo instala o exige en el host:

- `ca-certificates`
- `curl`
- `git`
- `gnupg`
- `jq`
- `lsb-release`
- `python3`
- `python3-pip`
- `python3-venv`
- `gh`
- `docker-ce`
- `docker-ce-cli`
- `containerd.io`
- `docker-buildx-plugin`
- `docker-compose-plugin`

Comprobacion minima previa:

- `sudo`
- `apt-get`
- `curl`
- `git`
- `python3`
- `python3-pip`
- `python3-venv`

## 2. Repositorios APT externos que se agregan

El bootstrap del host configura:

- repositorio oficial de Docker para Ubuntu
- repositorio oficial de GitHub CLI

## 3. Credenciales y accesos

Para que el bootstrap quede completo hacen falta:

- `GH_TOKEN` o `GITHUB_TOKEN`
- login valido de `gh`
- `docker login ghcr.io` usando el token de `gh`

Sin eso no falla toda la maquina, pero si queda cojo el consumo de GHCR y las validaciones de release.

## 4. Entorno Python del repo en el host

`bootstrap_ubuntu_tfg.sh` crea `.venv` e instala:

- `fastapi`
- `uvicorn`
- `python-multipart`
- `pydantic`
- `PyYAML`
- `httpx`
- `pytest`
- `pre-commit`

Ademas:

- actualiza `pip`
- instala hooks `pre-commit` y `pre-push`

## 5. Imagenes Docker locales que deja preparadas

El flujo del repo construye estas imagenes locales:

- `tfg/robot-base:local`
- `tfg/robot-unitree:local`
- `tfg/robot-app-dev:local`
- `tfg/robot-release:local`

Y puede validar estas imagenes publicadas desde GHCR:

- `ghcr.io/tfg-go2-ikerperez/robot-base:stable`
- `ghcr.io/tfg-go2-ikerperez/robot-unitree:stable`
- `ghcr.io/tfg-go2-ikerperez/robot-app-dev:stable`
- `ghcr.io/tfg-go2-ikerperez/robot-release:stable`

## 6. Base software dentro de los contenedores

### `robot-base`

Base:

- `osrf/ros:humble-desktop`

APT:

- `build-essential`
- `ca-certificates`
- `cmake`
- `curl`
- `git`
- `iproute2`
- `iputils-ping`
- `libasio-dev`
- `libeigen3-dev`
- `libtinyxml2-dev`
- `pkg-config`
- `python3-colcon-common-extensions`
- `python3-pip`
- `python3-rosdep`
- `python3-vcstool`
- `python3-venv`
- `ros-humble-rmw-cyclonedds-cpp`
- `ros-humble-rosbag2`
- `ros-humble-rosidl-default-generators`

### `robot-unitree`

APT adicional:

- `libboost-all-dev`
- `libfmt-dev`
- `libspdlog-dev`
- `libyaml-cpp-dev`

Repos externos importados desde `deps/robot.repos`:

- `unitree_sdk2`
- `unitree_sdk2_python`
- `unitree_ros2`

### `robot-app-dev`

APT adicional:

- `ffmpeg`
- `net-tools`

Python adicional dentro del contenedor:

- `pre-commit`
- `faster-whisper`
- `vosk`
- `numpy`
- `opencv-python`

## 7. Dependencias externas fijadas por manifiesto

`deps/robot.repos` fija estos repositorios:

- `https://github.com/unitreerobotics/unitree_sdk2.git`
- `https://github.com/unitreerobotics/unitree_sdk2_python.git`
- `https://github.com/unitreerobotics/unitree_ros2.git`

Se importan automaticamente en la build Docker de Unitree y, si hace falta checkout local, con:

```bash
./scripts/bootstrap_deps.sh
```

## 8. Que deja creado al terminar

En una pasada completa de bootstrap deberian quedar:

- `.venv`
- `var/bootstrap_logs/*`
- `var/mock_reports/latest.json`
- `var/diagnostics/bundles/latest.zip`
- `var/host_audit/latest/summary.json`
- imagenes Docker locales listas para `validate_repo`

## 9. Lo que el bootstrap nativo no instala por si solo

El bootstrap nativo deja listo el stack del repo, Docker y GHCR, pero **no instala automaticamente** el escritorio ROS del host como hace el bootstrap grafico de WSL.

Si quieres GUI ROS nativa en Ubuntu, añade en el host:

- `mesa-utils`
- `x11-apps`
- `dbus-x11`
- `ros-humble-desktop`
- `ros-humble-rviz2`
- `ros-humble-rqt`
- `ros-humble-rqt-common-plugins`
- `ros-humble-demo-nodes-cpp`
- `ros-humble-demo-nodes-py`
- `ros-humble-rmw-cyclonedds-cpp`
- `gz-harmonic` o `gazebo`

## 10. Orden minimo para una maquina vacia

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git python3 python3-pip python3-venv
mkdir -p ~/TFG
cd ~/TFG
git clone https://github.com/TFG-GO2-IkerPerez/TFG.git
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
export GH_TOKEN="<tu_token>"
./scripts/bootstrap_native_tfg.sh
```

Si ademas quieres GUI nativa en el host, instala despues los paquetes del bloque anterior.

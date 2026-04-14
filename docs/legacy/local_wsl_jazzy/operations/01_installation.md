# Instalacion

## Objetivo

Separar la instalacion ya cerrada para desarrollo en `WSL2 + Jazzy` del entorno final que todavia requiere validacion con hardware real.

## Cuando aplica

- primer arranque del repositorio
- onboarding tecnico
- preparacion de WSL2 o de Ubuntu nativo

## Entorno actual ya preparado

El entorno de desarrollo ya validado hoy es:

- `WSL2`
- `Ubuntu 24.04.4`
- `ROS 2 Jazzy`
- `.venv` del repo

No intentes instalar `ros-humble-*` por `apt` en este WSL actual. Para `Ubuntu 24.04`, el camino correcto es `Jazzy`.

## Arranque local de este repositorio

```powershell
.\scripts\bootstrap_dev.ps1
.\scripts\run_mock_stack.ps1
```

o

```bash
./scripts/bootstrap_dev.sh
./scripts/run_mock_stack.sh
```

## Instalacion automatizada en WSL2

El script principal para dejar WSL2 listo es:

```bash
sudo bash ./scripts/install_wsl_ros_jazzy.sh
```

Ese script instala:

- `ros-jazzy-desktop`
- `ros-jazzy-rosbag2`
- `ros-dev-tools`
- `python3-colcon-common-extensions`
- utilidades graficas y de red para WSL

## Entorno final recomendado para hardware real

Si Unitree real exige la matriz clasica:

- `Ubuntu 22.04`
- `ROS 2 Humble`

Seguir despues:

- [Entorno Ubuntu + ROS 2 + Unitree](C:\TFG\docs\usuario\01_Entorno_Ubuntu_ROS2_Unitree.md)
- [Red y acceso Go2W/D1](C:\TFG\docs\usuario\02_Red_y_acceso_Go2W_D1.md)
- [HTTPS en movil](C:\TFG\docs\usuario\03_HTTPS_en_movil.md)

## Validacion esperada

- el mock puede arrancar localmente
- WSL2 queda listo para desarrollo completo
- el salto a hardware real queda desacoplado

## Bloqueos

- la validacion final con robot real sigue fuera de esta sesion

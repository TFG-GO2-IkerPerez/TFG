# Versiones y compatibilidad

## Objetivo

Congelar la matriz de compatibilidad que guia el desarrollo y separar el entorno de desarrollo ya validado del entorno final recomendado para hardware real.

## Cuando aplica

- instalacion
- compilacion del workspace
- validacion con hardware real

## Entorno de desarrollo ya validado

- Windows host con `WSL2`
- Ubuntu en WSL: `24.04.4 LTS`
- usuario Linux: `tfg`
- ROS en WSL: `ROS 2 Jazzy`
- metapaquetes ROS instalados: `ros-jazzy-desktop` y `ros-jazzy-rosbag2`
- Python en WSL: `3.12`
- `ffmpeg`: `6.1.1-3ubuntu5`
- `faster-whisper`: `1.2.1`
- `vosk`: `0.3.45`
- WSLg disponible con renderer actual `llvmpipe`

## Repos Unitree descargados para referencia e integracion

- `unitree_sdk2`: `74e915b`
- `unitree_sdk2_python`: `ab0d8ae`
- `unitree_ros2`: `3ff13ea`
- `unitree_mujoco`: `1a37b05`

## Entorno final recomendado para hardware real

- Ubuntu `22.04`
- ROS 2 `Humble`
- Python `3.10`

## Regla de distribucion ROS

- `Ubuntu 24.04` en este proyecto se asocia a `ROS 2 Jazzy`
- `Ubuntu 22.04` se reserva para `ROS 2 Humble` si la integracion final con Unitree lo exige

## Integraciones objetivo

- `unitree_sdk2`
- `unitree_sdk2_python`
- `unitree_ros2`

## Regla de compatibilidad

La referencia valida no es un "Go2 generico", sino la combinacion exacta de:

- modelo `Go2W`
- firmware
- modo de control
- interfaz de red
- SDK
- version de ROS 2

## Validacion esperada

- el entorno WSL2 queda cerrado para desarrollo de software
- la combinacion final con robot real queda documentada tras laboratorio

## Bloqueos

- falta validar firmware, AI mode e interfaz efectiva del D1
- la matriz final con robot real sigue pendiente de laboratorio

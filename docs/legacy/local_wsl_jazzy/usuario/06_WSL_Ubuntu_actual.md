# 06. Estado del Ubuntu WSL actual

## Objetivo

Dejar por escrito el estado exacto del Ubuntu que ya he dejado operativo para el desarrollo diario.

## Cuando aplica

- si vas a seguir trabajando desde WSL2
- si quieres saber que esta realmente listo hoy
- si necesitas identificar solo los bloqueos finales

## Estado detectado

- distribucion: `Ubuntu 24.04.4 LTS`
- usuario: `tfg`
- modo WSL: `WSL2`
- raiz de trabajo Linux: `~/TFG`
- repo nativo Linux: `~/TFG/repo`
- ROS correcto por `apt` en este entorno: `Jazzy`
- `Humble` queda reservado para un posible `Ubuntu 22.04`

## Lo que ya he dejado preparado

1. ROS 2 Jazzy instalado en WSL2.
2. `rosdep` inicializado y actualizado.
3. `.venv` operativa en `~/TFG/repo`.
4. workspace compilado con `colcon`.
5. smoke test del gateway en Linux.
6. smoke test del orquestador ROS en Linux.
7. smoke test HTTP -> ROS en Linux.
8. `ffmpeg` instalado.
9. `vosk` validado con peticion real de audio.
10. `faster-whisper` validado con peticion real de audio y modelo `tiny`.
11. certificados HTTPS generables en `~/TFG/certs/mobile_local`.
12. repos de Unitree descargados en `~/TFG/downloads/unitree`.

## Comandos utiles ya disponibles

```bash
cd ~/TFG/repo
./scripts/bootstrap_dev.sh
./scripts/validate_repo.sh
./scripts/smoke_gateway.sh
./scripts/smoke_ros_orchestrator_wsl.sh
./scripts/smoke_http_ros_bridge_wsl.sh
./scripts/run_voice_stack_ros_wsl.sh
./scripts/run_voice_stack_vosk_wsl.sh
```

## Lo que sigue pendiente fuera de esta sesion

1. Publicar el puerto HTTPS a la LAN con PowerShell administrador.
2. Aceptar el certificado en el movil.
3. Validar red y robot reales.
4. Decidir si el entorno final del robot sera este WSL2 o Ubuntu nativo.

## Validacion esperada

- WSL2 queda como entorno serio de desarrollo
- la orquestacion de control por voz queda lista para seguir iterando

## Bloqueos

- acceso LAN desde movil requiere un paso de Windows con privilegios
- hardware real sigue fuera del alcance de esta sesion

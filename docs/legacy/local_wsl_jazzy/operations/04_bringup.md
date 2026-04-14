# Bring-up

## Objetivo

Describir el orden de arranque del sistema para evitar pruebas inconsistentes.

## Cuando aplica

- sesiones de desarrollo
- laboratorio
- demostraciones

## Orden de arranque recomendado hoy

1. validar entorno y dependencias
2. validar gateway mock
3. validar parser y supervisor
4. validar orquestador ROS en WSL2
5. validar HTTPS local
6. validar acceso desde movil por Tailscale
7. usar LAN solo como fallback
7. validar Unitree oficial por separado
8. integrar hardware real

## Comandos utiles

### Validacion local

```bash
./scripts/validate_repo.sh
./scripts/smoke_gateway.sh
./scripts/smoke_ros_orchestrator_wsl.sh
./scripts/smoke_http_ros_bridge_wsl.sh
./scripts/smoke_vosk_backend_wsl.sh
./scripts/smoke_faster_whisper_backend_wsl.sh
```

### Bring-up completo en WSL2

```bash
./scripts/run_voice_stack_ros_wsl.sh
```

o

```bash
./scripts/run_voice_stack_vosk_wsl.sh
```

### Publicacion recomendada para movil

```powershell
.\scripts\publish_tailscale_gateway.ps1
```

## Validacion esperada

- nunca se prueba hardware real sin haber pasado por mock y ROS local

## Bloqueos

- los launch reales de `go2_bridge` y `d1_bridge` quedan pendientes de hardware

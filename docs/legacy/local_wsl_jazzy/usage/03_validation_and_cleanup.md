# Validacion, smoke tests y limpieza

## Objetivo

Concentrar los comandos que verifican el repositorio y los scripts que lo dejan limpio tras las pruebas.

## Cuando aplica

- antes de entregar cambios
- antes de una demo
- despues de ejecutar pruebas locales

## Validacion completa

### Windows PowerShell

```powershell
.\scripts\validate_repo.ps1
```

### Linux o Ubuntu WSL

```bash
./scripts/validate_repo.sh
```

## Smoke tests utiles

### Gateway mock

```bash
./scripts/smoke_gateway.sh
```

### Orquestador ROS en WSL

```bash
./scripts/smoke_ros_orchestrator_wsl.sh
```

### Puente HTTP -> ROS en WSL

```bash
./scripts/smoke_http_ros_bridge_wsl.sh
```

### Backend Vosk en WSL

```bash
./scripts/smoke_vosk_backend_wsl.sh
```

### Backend faster-whisper en WSL

```bash
./scripts/smoke_faster_whisper_backend_wsl.sh
```

### Reporte local de preflight en WSL

```bash
./scripts/collect_wsl_preflight_report.sh
```

## Limpieza manual

### Windows PowerShell

```powershell
.\scripts\clean_repo.ps1
```

### Linux o Ubuntu WSL

```bash
./scripts/clean_repo.sh
```

## Validacion esperada

- `pytest` pasa
- la compilacion de sintaxis Python pasa
- el gateway mock responde
- el orquestador ROS responde
- Vosk carga y procesa una peticion de audio
- faster-whisper carga y procesa una peticion de audio
- queda un reporte local actualizado en `~/TFG/exports/wsl_preflight_report.md`
- el repo queda sin caches ni `__pycache__`

## Bloqueos

- si faltan dependencias Python o ROS, primero hay que ejecutar `bootstrap_dev`

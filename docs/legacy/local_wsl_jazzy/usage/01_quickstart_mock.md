# Quickstart del stack mock

## Objetivo

Arrancar el flujo mock local para validar captura, parser, seguridad y orquestacion sin hardware real.

## Cuando aplica

- desarrollo diario
- pruebas funcionales sin robot
- demostracion del pipeline software

## Pasos

### Windows PowerShell

```powershell
.\scripts\bootstrap_dev.ps1
.\scripts\run_mock_stack.ps1
```

### Linux o Ubuntu WSL

```bash
./scripts/bootstrap_dev.sh
./scripts/run_mock_stack.sh
```

### Variables opcionales

- `VOICE_GATEWAY_TRANSCRIBER=mock`
- `VOICE_GATEWAY_LANGUAGE=es`
- `VOICE_GATEWAY_FASTER_WHISPER_MODEL=small`
- `VOICE_GATEWAY_VOSK_MODEL_PATH=/home/tfg/TFG/downloads/models/vosk/vosk-model-small-es-0.42`

## Validacion esperada

- el servidor responde en `http://127.0.0.1:8000`
- la UI web abre desde `/`
- el estado responde en `/api/health`

## Bloqueos

- para acceso desde movil necesitas el flujo HTTPS documentado aparte

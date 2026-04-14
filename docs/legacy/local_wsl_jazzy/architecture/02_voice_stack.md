# Stack de voz

## Objetivo

Resumir de forma corta pero completa todo el stack que interviene en captura, transporte, transcripcion, interpretacion, seguridad, orquestacion y trazabilidad de la voz.

## Flujo extremo a extremo

```text
smartphone / PC
-> navegador web
-> getUserMedia + MediaRecorder
-> audio/webm o texto
-> FastAPI / Uvicorn
-> ASR (mock / vosk / faster-whisper)
-> parser por reglas
-> supervisor de seguridad
-> task manager o ROS orchestrator
-> runtime mock o hardware real
-> payload, logs y trazas de actividad
```

## Tecnologias implicadas

| Capa | Funcion | Tecnologias |
|---|---|---|
| Captura | microfono y push-to-talk | `getUserMedia`, `MediaRecorder`, `audio/webm` |
| UI | control movil tipo app | `HTML`, `CSS`, `JavaScript` |
| Transporte | texto y audio al backend | `HTTPS`, `fetch`, `multipart/form-data`, JSON |
| API | entrada y salida del gateway | `FastAPI`, `Uvicorn` |
| ASR | voz a texto | `mock`, `Vosk`, `faster-whisper` |
| Conversion audio | adaptar audio para Vosk | `ffmpeg`, `wav`, `mono`, `16 kHz` |
| NLU ligera | texto a comando | parser propio por reglas |
| Seguridad | aceptar, bloquear o pedir confirmacion | `SafetySupervisor` |
| Orquestacion | ejecutar flujo de alto nivel | `TaskManager`, `ROS 2 Jazzy`, servicio `/hri/submit_high_level_command` |
| Ejecucion | simulacion o robot | `mock_hw`, `go2_bridge`, `d1_bridge` |
| Trazabilidad | guardar audios y payloads | `voice_gateway_activity`, JSON, ficheros audio |

## Backends de voz actuales

- principal de desarrollo rapido: `mock`
- ASR ligero y offline: `Vosk`
- ASR principal real de la PoC: `faster-whisper`
- wake word y LLM: fuera del camino critico de esta version

## Archivos principales

### Captura y UI

- [index.html](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\static\index.html)
- [app.js](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\static\app.js)
- [styles.css](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\static\styles.css)

### Gateway y ASR

- [app.py](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\app.py)
- [config.py](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\config.py)
- [asr.py](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\asr.py)
- [activity_store.py](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\activity_store.py)
- [ros_client.py](C:\TFG\tfg_ws\src\voice_gateway\voice_gateway\ros_client.py)

### Logica de dominio

- [parser.py](C:\TFG\tfg_ws\src\intent_parser\intent_parser\parser.py)
- [policies.py](C:\TFG\tfg_ws\src\safety_supervisor\safety_supervisor\policies.py)
- [manager.py](C:\TFG\tfg_ws\src\task_manager\task_manager\manager.py)
- [ros_orchestrator.py](C:\TFG\tfg_ws\src\task_manager\task_manager\ros_orchestrator.py)
- [ros_adapter.py](C:\TFG\tfg_ws\src\task_manager\task_manager\ros_adapter.py)

### Contratos ROS

- [HighLevelCommand.msg](C:\TFG\tfg_ws\src\go2_d1_interfaces\msg\HighLevelCommand.msg)
- [ExecutionResult.msg](C:\TFG\tfg_ws\src\go2_d1_interfaces\msg\ExecutionResult.msg)
- [SubmitHighLevelCommand.srv](C:\TFG\tfg_ws\src\go2_d1_interfaces\srv\SubmitHighLevelCommand.srv)

## Endpoints del stack de voz

- `GET /api/health`
- `GET /api/status`
- `POST /api/text-command`
- `POST /api/audio-command`
- `GET /api/activity/recent`
- `GET /api/activity/events/{event_id}`
- `GET /api/activity/audio/{event_id}`

## Variables de entorno clave

- `VOICE_GATEWAY_TRANSCRIBER`
- `VOICE_GATEWAY_LANGUAGE`
- `VOICE_GATEWAY_FASTER_WHISPER_MODEL`
- `VOICE_GATEWAY_FASTER_WHISPER_DEVICE`
- `VOICE_GATEWAY_FASTER_WHISPER_COMPUTE_TYPE`
- `VOICE_GATEWAY_VOSK_MODEL_PATH`
- `VOICE_GATEWAY_VOSK_SAMPLE_RATE_HZ`
- `VOICE_GATEWAY_USE_ROS_ORCHESTRATOR`
- `VOICE_GATEWAY_ROS_SERVICE_NAME`
- `VOICE_GATEWAY_ACTIVITY_ROOT`
- `VOICE_GATEWAY_ACTIVITY_RECENT_LIMIT`

## Scripts operativos principales

- [launch_voice_control_stack.ps1](C:\TFG\scripts\launch_voice_control_stack.ps1)
- [run_voice_stack_ros_wsl.sh](C:\TFG\scripts\run_voice_stack_ros_wsl.sh)
- [run_https_gateway_wsl.sh](C:\TFG\scripts\run_https_gateway_wsl.sh)
- [run_voice_stack_vosk_wsl.sh](C:\TFG\scripts\run_voice_stack_vosk_wsl.sh)
- [publish_tailscale_gateway.ps1](C:\TFG\scripts\publish_tailscale_gateway.ps1)
- [smoke_vosk_backend_wsl.sh](C:\TFG\scripts\smoke_vosk_backend_wsl.sh)
- [smoke_faster_whisper_backend_wsl.sh](C:\TFG\scripts\smoke_faster_whisper_backend_wsl.sh)

## Ficheros y salidas que genera

- comandos mock: `var/mock_hw/command_log.jsonl`
- audios y payloads web: `var/voice_gateway_activity/`
- logs WSL:
  - `~/TFG/logs/voice_orchestrator.log`
  - `~/TFG/logs/voice_gateway_https.log`

## Decision actual del proyecto

- entrada principal: smartphone por web
- fallback: texto y micro del PC
- ASR principal real: `faster-whisper`
- ASR de respaldo: `Vosk`
- interpretacion: reglas cerradas y defendibles
- orquestacion: ROS como columna vertebral

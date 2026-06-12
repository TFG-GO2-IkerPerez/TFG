# voice_gateway

## Propósito

Gateway FastAPI del asistente HRI: transporte HTTP, UI web `/demo`, diálogo
proactivo cerrado y puente hacia el orquestador ROS.

## Dependencias

- `fastapi`
- `uvicorn`
- `intent_parser`
- `safety_supervisor`
- `task_manager`

## Entradas y salidas

- entrada: texto y audio por HTTP (ASR `mock`, `faster-whisper`, `vosk` u `openai` vía `VOICE_GATEWAY_TRANSCRIBER`)
- salida: transcripción, frame semántico, decisión de seguridad, resultado de ejecución y estado runtime real
- TTS: Piper local (`VOICE_GATEWAY_TTS_BACKEND=piper`); sin fallback automático a voz del navegador

## Endpoints clave

- `/api/text-command`, `/api/dialogue-turn`, `/api/dialogue-execute` (con anti-replay y confirmación explícita)
- `/api/action-contract` (contrato cerrado de 23 acciones ejecutables)
- `/api/runtime/action-state`, `/api/runtime/events` (SSE) y `/api/runtime/policy`: estado real publicado por ROS en `/tfg/hri/action_state`
- Guard de servidor: mientras el runtime está ocupado, las órdenes normales se rechazan con `409 runtime_busy`; estado/parada/emergencia pasan siempre

## Estado

Operativo en simulación (Gazebo/Nav2) y en modo offline mock. Servido por
Docker en la demo (`run_voice_nav2_demo.sh`; reconstruir con
`--rebuild-gateway` tras tocar estáticos). Cubierto por
`tests/test_voice_gateway_api.py` y los playbooks de diálogo.

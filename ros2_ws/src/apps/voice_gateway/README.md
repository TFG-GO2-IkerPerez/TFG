# voice_gateway

## Proposito

Gateway FastAPI del asistente HRI: transporte HTTP, UI avanzada `/demo`,
dialogo proactivo cerrado y puente hacia el orquestador ROS.

## Dependencias

- `fastapi`
- `uvicorn`
- `intent_parser`
- `safety_supervisor`
- `task_manager`

## Entradas y salidas

- entrada: texto y audio por HTTP;
- ASR: `mock`, `faster-whisper`, `vosk` u `openai`;
- salida: transcripcion, frame semantico, decision de seguridad, ejecucion y
  estado runtime real;
- TTS: Piper local; no existe fallback automatico a la voz del navegador.

## Endpoints clave

- `/api/text-command`
- `/api/dialogue-turn`
- `/api/dialogue-execute`
- `/api/action-contract`: contrato cerrado de 28 acciones ejecutables
- `/api/runtime/action-state`
- `/api/runtime/events`
- `/api/runtime/policy`

Durante una accion ocupada, las ordenes normales se rechazan con
`409 runtime_busy`. Estado, parada y emergencia siguen disponibles. Los
recorridos guiados usan `phase=awaiting_choice` para pausar en cada objetivo y
aceptar una affordance contextual o `continue_guided_route`.

## Estado

Operativo en simulacion Gazebo/Nav2 y en modo offline mock. En la demo se sirve
desde Docker mediante `run_voice_nav2_demo.sh`; despues de cambiar codigo o
estaticos se reconstruye con `--rebuild-gateway`.

Pruebas principales:

```bash
.venv/bin/python -m pytest tests -q --maxfail=1 --durations=20
./scripts/smoke_hri_dialogue_playbooks.sh
./scripts/smoke_hri_guided_routes.sh
```

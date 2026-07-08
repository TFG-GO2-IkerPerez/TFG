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
  - devuelve `semantic_frame` del grafo cerrado y adjunta
    `semantic_interpreter` como candidato validado no actuante
- `/api/dialogue-execute`
- `/api/action-contract`: contrato cerrado de 28 acciones ejecutables
- `/api/semantic-interpreter-candidate-schema`: contrato estricto del interprete
  semantico opcional, incluido `reparse_hint` con frase canonica auditable
- `/api/semantic-interpret`: convierte texto natural en candidato JSON validado;
  no publica ROS ni llama a `TaskManager`
- `/api/runtime/action-state`
- `/api/runtime/events`
- `/api/runtime/policy`

## SemanticInterpreter

El interprete semantico no ejecuta. Se usa en dos puntos controlados:

- `VOICE_GATEWAY_SEMANTIC_INTERPRETER_ATTACH_DIALOGUE=1` adjunta evidencia
  `semantic_interpreter` a `/api/dialogue-turn`.
- `VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVER_UNKNOWN_TEXT=1` permite que una
  orden `unknown` se convierta en `reparse_hint.canonical_text` y se reparsee por
  `RuleIntentParser`. Si el parser cerrado no acepta esa frase, la orden sigue
  bloqueada.
- `VOICE_GATEWAY_SEMANTIC_INTERPRETER_RECOVERY_MIN_CONFIDENCE=0.80` fija el
  umbral minimo para aceptar una recuperacion semantica. El valor por defecto
  esta por debajo de las respuestas compactas de Gemini usadas en los tests
  (`0.82`), pero la ejecucion sigue pasando por el parser cerrado y Safety.

El backend `rules` cubre frases naturales frecuentes de laboratorio sin llamar
a modelos ni red. Normaliza alias de objeto y color (`bola`, `balon`, `vaso`,
`macuto`, plurales de colores), referencias espaciales (`izquierda`, `derecha`,
`fondo`, `mas cercano`) y distancias simples (`dos metros`). La frase canonica
mantiene genero y articulos (`la taza roja`, `la mochila negra`, `al cono
amarillo`) para que la recuperacion sea auditable y legible en el Centro de
Control.

`cloud_gemini` es opcional y se activa solo con `TFG_SEMANTIC_BACKEND=cloud`
o `VOICE_GATEWAY_SEMANTIC_INTERPRETER_BACKEND=cloud_gemini` mas
`GEMINI_API_KEY`. Usa Gemini Structured Outputs para proponer el mismo
`semantic_interpreter_candidate`; si falta clave, falla la red, falla el schema o
aparece una accion critica sin evidencia local, vuelve a `rules_fallback`. No
publica ROS, no llama TaskManager y no envia imagenes ni telemetria sensible.
Aunque este backend este activo, se llama solo cuando `rules` no resuelve bien
la frase o necesita aclaracion; una orden clara como `robot estado` no gasta
RPM. En `/api/dialogue-turn`, la misma evidencia `semantic_interpreter` se
reutiliza para recuperar el comando y evitar una segunda llamada cloud.

La clave se configura en el entorno local, nunca en Git:

```bash
cp .env.example .env
# editar .env:
# TFG_SEMANTIC_BACKEND=cloud
# GEMINI_API_KEY=
# pegar la clave real solo en .env local, despues del signo igual
./scripts/tfg_control_center.sh
```

`scripts/tfg_control_center.sh` y `scripts/run_voice_nav2_demo.sh` cargan `.env`
si existe. La demo critica sigue funcionando con `rules` aunque no haya internet,
clave ni cuota API.

Durante una accion ocupada, las ordenes normales se rechazan con
`409 runtime_busy`. Estado, parada y emergencia siguen disponibles. Los
recorridos guiados usan `phase=awaiting_choice` para pausar en cada objetivo y
aceptar una affordance contextual o `continue_guided_route`. En esa pausa,
`continua`, `sigue`, `siguiente` y `vamos` se canonicalizan a `siguiente
objetivo`; fuera de una ruta guiada no activan continuacion.

Las respuestas cortas de confirmacion y cancelacion son parte del contrato de
dialogo: `si`, `vale`, `dale`, `ok` y `de acuerdo` preparan el candidato
pendiente; `no`, `mejor no`, `no gracias` o `cancelalo` lo descartan. Las
frases de parada tienen prioridad y se parsean como `stop`, por ejemplo
`no para`, `no te muevas`, `no sigas` e `interrumpe la orden`. `repite`,
`otra vez` y `ultima orden` recuperan el candidato actual o la ultima orden del
historial como previsualizacion confirmable; no ejecutan por si mismas.

`/api/runtime/policy` tambien fija el contrato de narracion para UI/voz: las
acciones largas solo reciben una frase inicial de aceptacion. El exito no se
anuncia hasta observar `action_state.phase=completed` por
`/api/runtime/events` o `/api/runtime/action-state`; `failed`, `blocked`,
`canceled` y `emergency_stopped` son terminales no exitosos.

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

# Stack de voz

## Flujo

```text
Smartphone o navegador
-> UI web
-> FastAPI voice_gateway
-> ASR (mock | faster-whisper | vosk)
-> intent_parser
-> safety_supervisor
-> task_manager
-> ROS service o mock
```

## Tecnologias implicadas

- UI web estatica en `voice_gateway/static`
- `FastAPI` para HTTP y subida de audio
- `httpx` para smoke tests y llamadas internas
- `faster-whisper` y `vosk` como backends ASR opcionales
- parser por reglas desacoplado del hardware
- supervisor de seguridad
- trazabilidad de eventos y audios en `var/voice_gateway_activity`

## Archivos principales

- [index.html](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\static\index.html)
- [app.js](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\static\app.js)
- [styles.css](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\static\styles.css)
- [app.py](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\app.py)
- [config.py](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\config.py)
- [asr.py](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\asr.py)
- [activity_store.py](C:\TFG\TFG\ros2_ws\src\apps\voice_gateway\voice_gateway\activity_store.py)
- [parser.py](C:\TFG\TFG\ros2_ws\src\core\intent_parser\intent_parser\parser.py)
- [policies.py](C:\TFG\TFG\ros2_ws\src\core\safety_supervisor\safety_supervisor\policies.py)
- [manager.py](C:\TFG\TFG\ros2_ws\src\core\task_manager\task_manager\manager.py)
- [ros_orchestrator.py](C:\TFG\TFG\ros2_ws\src\core\task_manager\task_manager\ros_orchestrator.py)

## Variables relevantes

- `VOICE_GATEWAY_TRANSCRIBER`
- `VOICE_GATEWAY_LANGUAGE`
- `VOICE_GATEWAY_USE_ROS_ORCHESTRATOR`
- `VOICE_GATEWAY_ROS_SERVICE_NAME`
- `VOICE_GATEWAY_FASTER_WHISPER_*`
- `VOICE_GATEWAY_VOSK_*`
- `VOICE_GATEWAY_ACTIVITY_ROOT`

## Criterio de calidad

El stack de voz solo se considera estable cuando:

- responde `GET /api/health`
- registra actividad reciente
- acepta texto y audio
- ejecuta el flujo mock completo
- mantiene la misma semantica tanto en host como en contenedor

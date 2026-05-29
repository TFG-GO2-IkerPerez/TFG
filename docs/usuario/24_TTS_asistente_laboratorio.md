# TTS del asistente de laboratorio

## Decision tecnica

El asistente usa dos niveles de salida hablada:

1. **Piper local** como backend recomendado para el TFG.
   - Funciona offline en Ubuntu.
   - No consume tokens.
   - Es reproducible en simulacion y laboratorio.
   - Evita depender de cuentas cloud durante una prueba con el robot.

2. **TTS del navegador** como fallback seguro.
   - No requiere instalacion.
   - Sirve para desarrollo rapido y para maquinas donde Piper aun no este preparado.
   - No es el objetivo final, pero evita que la interfaz quede muda.

Los TTS cloud de OpenAI o Gemini quedan como opcion futura de calidad, no como dependencia base. Para el TFG interesa que el robot pueda hablar aunque no haya internet ni cuota de API.

## Instalacion en Ubuntu

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_tts_piper.sh
./scripts/doctor_ubuntu_tts.sh
```

El bootstrap instala `piper-tts` en `.venv` y descarga una voz espanola en:

```text
.deps/piper/voices/es_ES-davefx-medium.onnx
.deps/piper/voices/es_ES-davefx-medium.onnx.json
```

Si la descarga falla, no se bloquea el stack: el gateway sigue usando el TTS del navegador.

## Variables de configuracion

```bash
VOICE_GATEWAY_TTS_BACKEND=piper
VOICE_GATEWAY_PIPER_COMMAND=/home/tfgold/TFG/TFG/.venv/bin/piper
VOICE_GATEWAY_PIPER_MODEL=/home/tfgold/TFG/TFG/.deps/piper/voices/es_ES-davefx-medium.onnx
VOICE_GATEWAY_PIPER_CONFIG=/home/tfgold/TFG/TFG/.deps/piper/voices/es_ES-davefx-medium.onnx.json
VOICE_GATEWAY_TTS_MAX_CHARS=600
```

En Docker, las rutas internas son:

```bash
VOICE_GATEWAY_PIPER_COMMAND="python3 -m piper"
VOICE_GATEWAY_PIPER_MODEL=/workspace/.deps/piper/voices/es_ES-davefx-medium.onnx
VOICE_GATEWAY_PIPER_CONFIG=/workspace/.deps/piper/voices/es_ES-davefx-medium.onnx.json
```

## Endpoints

```text
GET  /api/tts/status
POST /api/tts/speak
GET  /api/tts/audio/{filename}
```

`/api/tts/speak` devuelve `audio_url` cuando Piper genera un WAV. Si el backend activo es `browser`, devuelve `client_browser_fallback` y la interfaz reproduce la frase con `speechSynthesis`.

## Validacion

Con el gateway arrancado:

```bash
./scripts/smoke_tts_gateway.sh
```

Dentro del orquestador general:

```bash
./scripts/tfg_ubuntu_workstation.sh validate
./scripts/tfg_ubuntu_workstation.sh smoke --headless
```

## Frontera con robot real

Piper habla desde el host Ubuntu o desde el navegador local. No escribe nada en el Go2 ni usa su altavoz interno. Si mas adelante se quiere que el sonido salga por el robot, se debera anadir un adaptador de audio real separado y validado, igual que se separa movimiento simulado de movimiento real.

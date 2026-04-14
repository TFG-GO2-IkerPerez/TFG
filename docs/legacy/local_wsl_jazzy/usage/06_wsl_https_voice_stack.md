# Stack ROS + HTTPS + voz en WSL

## Objetivo

Documentar el arranque operativo del stack de voz y orquestacion sobre Ubuntu WSL2.

## Cuando aplica

- si trabajas desde `~/TFG/repo`
- si quieres usar HTTPS local
- si quieres la orquestacion ROS con UI web

## Modos disponibles

### Modo ROS + HTTPS con transcriber mock

```bash
cd ~/TFG/repo
./scripts/run_voice_stack_ros_wsl.sh
```

### Modo ROS + HTTPS con Vosk

```bash
cd ~/TFG/repo
./scripts/run_voice_stack_vosk_wsl.sh
```

## Endpoints utiles

- `https://localhost:8443/`
- `https://localhost:8443/api/health`
- `https://localhost:8443/api/text-command`
- `https://localhost:8443/api/audio-command`
- `https://<tu-dns-de-tailscale>/`

## Logs y runtime

- `~/TFG/logs/voice_orchestrator.log`
- `~/TFG/logs/voice_gateway_https.log`
- `~/TFG/runtime/voice_orchestrator.pid`

## Validacion esperada

- el orquestador ROS arranca
- el gateway HTTPS queda expuesto en `8443`
- el gateway puede publicarse por Tailscale
- `/api/health` devuelve `ros_orchestrator=true`

## Bloqueos

- si no usas Tailscale, para acceso desde movil fuera de localhost necesitas publicar el puerto desde Windows

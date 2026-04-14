# Lanzador unificado y trazas

## Objetivo

Documentar el arranque unico del stack de voz y la capa tecnica donde quedan guardados audios y payloads.

## Cuando aplica

- al querer levantar todo el stack con una sola orden
- al revisar donde se guardan las peticiones del movil
- al auditar entradas de voz y respuestas del sistema

## Script principal

- [launch_voice_control_stack.ps1](C:\TFG\scripts\launch_voice_control_stack.ps1)

Este script hace:

1. sincroniza `~/TFG/repo`
2. regenera certificados HTTPS locales
3. para procesos anteriores
4. lanza `ROS + HTTPS + gateway`
5. espera `health check`
6. ejecuta un smoke test de texto
7. publica la URL por Tailscale

## Salidas tecnicas

### API

- `https://localhost:8443/api/health`
- `https://localhost:8443/api/status`
- `https://localhost:8443/api/activity/recent?limit=10`

### Almacenamiento

- audios y eventos: `C:\TFG\var\voice_gateway_activity`
- eventos JSON: `C:\TFG\var\voice_gateway_activity\events`
- audios: `C:\TFG\var\voice_gateway_activity\audio`

### UI

La pestaña `Actividad` incluye ahora un bloque de `Trazas recientes` que consume `GET /api/activity/recent`.

## Validacion esperada

- el script deja URL movil, health check y feed de actividad listos
- cada comando de texto o audio crea un evento
- cada comando de audio guarda su fichero y su payload

# Validacion mock

## Objetivo

El stack mock ya no se valida solo con `GET /api/health`. La validacion contractual ahora exige:

- campanas versionadas,
- persistencia de actividad en `var/voice_gateway_activity`,
- persistencia de ejecuciones en `var/mock_hw/command_log.jsonl`,
- metricas operativas en `var/diagnostics/metrics.json` y `metrics.prom`,
- informe maquina-legible en `var/mock_reports/latest.json`.

## Campanas disponibles

- `baseline_contract`
- `voice_text_smoke`
- `voice_audio_smoke`
- `safety_confirmation`
- `state_regression`
- `mock_end_to_end`
- `voice_visual_demo_text`
- `voice_simulation_audio_demo`

La ruta corta y estable sigue siendo `baseline_contract`. La ruta amplia para revision diaria o antes de PR/release es `all`.
La ruta de demostracion garantizada para sesion tecnica sin robot es `voice_simulation_audio_demo` con backend `mock`.
La ruta de validacion textual para backends reales de micro o cloud es `voice_visual_demo_text`.

## Rutas canonicas

### Windows

Validacion base:

```powershell
.\scripts\validate_repo.ps1
```

Campanas ampliadas sin rehacer toda la cadena:

```powershell
.\scripts\run_mock_stack.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
.\scripts\down_tfg_stack.ps1
```

Demo de sesion tecnica:

```powershell
.\scripts\run_voice_demo.ps1
```

Demo con micro local:

```powershell
.\scripts\run_voice_demo.ps1 -Backend whisper
```

Demo con transcripcion cloud:

```powershell
$env:OPENAI_API_KEY="<clave>"
.\scripts\run_voice_demo.ps1 -Backend openai
```

### Ubuntu

Validacion base:

```bash
./scripts/validate_repo.sh
```

Campanas ampliadas:

```bash
./scripts/run_mock_stack.sh
./scripts/validate_mock_campaigns.sh
./scripts/collect_diagnostics.sh
./scripts/down_tfg_stack.sh
```

Demo de sesion tecnica:

```bash
bash ./scripts/run_voice_demo.sh
```

Demo con micro local:

```bash
bash ./scripts/run_voice_demo.sh --backend whisper
```

## Que verifica el runner

Por cada paso de campana:

- `command.action`
- `command.target`
- `outcome.accepted`
- `outcome.executed`
- `outcome.requires_confirmation`
- evento persistido en `/api/activity/recent`
- evento persistido en `events/<event_id>.json`

Por campana o por ejecucion completa:

- estado final de `/api/status`
- modo del gateway: `mock_runtime` o `ros_service_proxy`
- crecimiento de `command_log.jsonl` segun comandos realmente ejecutados
- crecimiento de eventos persistidos en `var/voice_gateway_activity/events`
- escritura de `var/mock_reports/latest.json`

## Endpoints operativos minimos

- `/api/health`
- `/api/status`
- `/api/activity/recent`
- `/api/metrics`
- `/api/diagnostics/summary`
- `/api/diagnostics/bundle/latest`
- `/api/action-contract`

## Artefactos esperados

- `var/mock_reports/latest.json`
- `var/mock_reports/<timestamp>-<campaign>.json`
- `var/diagnostics/metrics.json`
- `var/diagnostics/metrics.prom`
- `var/diagnostics/bundles/latest.zip`

## Criterio de aceptacion del bloque mock

- `validate_repo` en verde
- `validate_mock_campaigns` en verde
- `collect_diagnostics` genera bundle reutilizable
- el gateway expone metricas y resumen de diagnostico
- `command_log.jsonl` y `voice_gateway_activity` crecen de forma coherente con la campana

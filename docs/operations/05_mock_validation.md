# Validación mock

## Objetivo

El stack mock ya no se valida solo con `GET /api/health`. La validación contractual ahora exige:

- campañas versionadas,
- persistencia de actividad en `var/voice_gateway_activity`,
- persistencia de ejecuciones en `var/mock_hw/command_log.jsonl`,
- métricas operativas en `var/diagnostics/metrics.json` y `metrics.prom`,
- informe máquina-legible en `var/mock_reports/latest.json`.

## Campañas disponibles

- `baseline_contract`
- `voice_text_smoke`
- `voice_audio_smoke`
- `safety_confirmation`
- `state_regression`
- `mock_end_to_end`

La ruta corta y estable sigue siendo `baseline_contract`. La ruta amplia para revisión diaria o antes de promoción es `all`.

## Rutas canónicas

### Windows

Validación base:

```powershell
.\scripts\validate_repo.ps1
```

Campañas ampliadas sin rehacer toda la cadena:

```powershell
.\scripts\run_mock_stack.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
.\scripts\down_tfg_stack.ps1
```

### Ubuntu

Validación base:

```bash
./scripts/validate_repo.sh
```

Campañas ampliadas:

```bash
./scripts/run_mock_stack.sh
./scripts/validate_mock_campaigns.sh
./scripts/collect_diagnostics.sh
./scripts/down_tfg_stack.sh
```

## Qué verifica el runner

Por cada paso de campaña:

- `command.action`
- `command.target`
- `outcome.accepted`
- `outcome.executed`
- `outcome.requires_confirmation`
- evento persistido en `/api/activity/recent`
- evento persistido en `events/<event_id>.json`

Por campaña o por ejecución completa:

- estado final de `/api/status`
- modo del gateway: `mock_runtime` o `ros_service_proxy`
- crecimiento de `command_log.jsonl` según comandos realmente ejecutados
- crecimiento de eventos persistidos en `var/voice_gateway_activity/events`
- escritura de `var/mock_reports/latest.json`

## Endpoints operativos mínimos

- `/api/health`
- `/api/status`
- `/api/activity/recent`
- `/api/metrics`
- `/api/diagnostics/summary`
- `/api/diagnostics/bundle/latest`

## Artefactos esperados

- `var/mock_reports/latest.json`
- `var/mock_reports/<timestamp>-<campaign>.json`
- `var/diagnostics/metrics.json`
- `var/diagnostics/metrics.prom`
- `var/diagnostics/bundles/latest.zip`

## Criterio de aceptación del bloque mock

- `validate_repo` en verde
- `validate_mock_campaigns` en verde
- `collect_diagnostics` genera bundle reutilizable
- el gateway expone métricas y resumen de diagnóstico
- `command_log.jsonl` y `voice_gateway_activity` crecen de forma coherente con la campaña

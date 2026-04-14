# Contratos e interfaces públicas

## Objetivo

Documentar los contratos del flujo mock como referencia inicial para la integración real.

## Cuándo aplica

- cambios de API
- adaptación de bridges
- evolución de pruebas

## Endpoints web

### `GET /api/health`

- devuelve estado del gateway
- informa del backend de transcripción y lenguaje configurado

### `GET /api/status`

- devuelve snapshot del `task_manager` y del `mock_hw`

### `POST /api/text-command`

- entrada: texto, `auto_confirm`, `source`
- salida: transcripción, comando parseado y resultado de orquestación

### `POST /api/audio-command`

- entrada: archivo de audio, `auto_confirm`, `mock_transcript` opcional
- salida: transcripción, comando parseado y resultado de orquestación

## Modelos lógicos

### `HighLevelCommand`

- `raw_text`
- `normalized_text`
- `action`
- `target`
- `parameters`
- `confidence`
- `requires_confirmation`
- `source`
- `matched_rule`

### `SafetyDecision`

- `allowed`
- `requires_confirmation`
- `safety_level`
- `reason`

### `task_manager`

Estados operativos esperados:

- `idle`
- `awaiting_confirmation`
- `executing`

## Contratos ROS 2 previstos

- `msg/HighLevelCommand.msg`
- `msg/ExecutionResult.msg`
- `srv/SubmitHighLevelCommand.srv`

## Validación esperada

- toda integración futura con Unitree respeta estos contratos o actualiza docs y tests

## Bloqueos

- falta compilación real en entorno ROS 2 Humble


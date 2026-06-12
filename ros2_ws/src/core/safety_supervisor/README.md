# safety_supervisor

## Propósito

Aplica políticas de validación y confirmación sobre comandos de alto nivel.

## Dependencias

- `intent_parser`
- `pydantic`

## Entradas y salidas

- entrada: `HighLevelCommand`
- salida: `SafetyDecision`

Políticas: geofence software, límites de distancia/giro, confirmación
explícita (doble confirmación para brazo real) y deny-by-default en los
perfiles `HARDWARE_*` (`HARDWARE_SAFE_LAB` bloquea todo movimiento; los
micro-movimientos, navegación y brazo reales exigen flags
`TFG_GO2_REAL_*_ENABLE=1` explícitos). Stop, estado y abort pasan siempre.

## Estado

Implementado y cubierto por `tests/test_safety_supervisor.py`.

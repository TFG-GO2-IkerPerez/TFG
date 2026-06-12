# go2_d1_interfaces

## Proposito

Centralizar contratos compartidos entre voz, seguridad, orquestacion y bridges.

## Dependencias

- ROS 2 Humble
- `rosidl_default_generators`

## Entradas y salidas

- mensajes `HighLevelCommand` y `ExecutionResult`
- servicio `SubmitHighLevelCommand`

`SubmitHighLevelCommand` conserva `auto_confirm` por compatibilidad, pero usa
`confirmation_count` como contrato explicito. Esto permite diferenciar una
confirmacion normal de la doble confirmacion requerida para brazo real y otros
pasos fisicos de alto riesgo.

`ExecutionResult` devuelve tambien `required_confirmations` y
`confirmations_provided`, de modo que RViz, la UI web o un cliente CLI puedan
explicar por que una orden quedo pendiente.

## Estado

Contratos definidos, compilados y en uso en Ubuntu 22.04 nativo con ROS 2
Humble. El servicio `/hri/submit_high_level_command` y los topics
`/hri/high_level_command` y `/hri/execution_result` están protegidos por
`tests/test_hri_ros_interface_contract.py`. Desde 2026-06, `HighLevelCommand`
publicado en el topic representa una orden ya validada por seguridad
(ejecutable post-supervisor), y `/hri/execution_result` queda como telemetría.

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

Contratos iniciales definidos. Compilacion real pendiente de entorno ROS 2
Humble cuando se ejecute en Ubuntu nativo.

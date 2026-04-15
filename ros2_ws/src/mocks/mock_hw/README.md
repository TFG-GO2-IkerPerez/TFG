# mock_hw

## Propósito

Simula Go2W y D1 para validar la lógica del proyecto sin hardware real.

## Dependencias

- `intent_parser`

## Roles expuestos

- `mock_hri_input`: cliente manual del servicio HRI
- `mock_go2_bridge`: observador y estado mock de la base
- `mock_d1_bridge`: observador y estado mock del brazo
- `mock_robot_state`: réplica del snapshot agregado del robot
- `mock_execution_feedback`: réplica del feedback de ejecución

## Entradas y salidas

- entrada principal: `go2_d1_interfaces/HighLevelCommand`
- salidas principales:
  - `/mock/go2_bridge/state`
  - `/mock/d1_bridge/state`
  - `/mock/robot_state`
  - `/mock/execution_feedback`

## Estado

Implementado como capa de validación local. No debe mezclarse con hardware real ni usarse como bridge final.

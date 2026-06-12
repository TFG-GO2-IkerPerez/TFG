# mock_hw

## Propósito

Simula Go2W y D1 para validar la lógica sin hardware real.

## Dependencias

- `intent_parser`

## Entradas y salidas

- entrada: `HighLevelCommand`
- salida: snapshot y registro de ejecución mock

Componentes principales:

- `turtlebot_sim_adapter.py`: adapta órdenes HRI a TurtleBot3/Nav2 en Gazebo
  (geofence triple, cancelación de goals, parada reactiva por `/odom`) y
  publica el estado de acción real en `/tfg/hri/action_state` además de los
  mocks de cámara/ArUco/brazo embebidos en `/tfg/sim_demo/*`.
- `action_state.py`: contrato puro `tfg.hri.action_state.v1` (fases
  accepted/dispatching/navigating/dwell/completed/failed/blocked/...).
- `sim_catalog.py`: catálogo único de escenarios `lab_*` compartido con el
  generador de mundos.
- `ros_nodes.py`: mocks de bridges para el modo Docker offline.

## Estado

Implementado como capa de validación local y runtime de simulación. No debe
mezclarse con hardware real ni usarse como bridge final.

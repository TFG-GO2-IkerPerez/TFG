# Red y robot real

## Politica

- `hw` solo se homologa en Ubuntu 22.04 nativo
- `network_mode: host` se usa solo para integracion real
- `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`
- `ROS_DOMAIN_ID` debe ser comun entre procesos que deban descubrirse
- la validacion previa de GHCR debe hacerse antes del arranque real de `hw-release`

## Pendiente de prueba fisica

- comprobar descubrimiento DDS por Wi-Fi
- validar latencia PC offboard hacia robot
- cerrar IPs, interfaces y reglas de red reales
- confirmar que Go2W y D1 exponen los canales esperados

## Criterio de aceptacion

El perfil `hw` no se considera estable hasta ejecutar una prueba real con robot y registrar resultado en `docs/status/CURRENT_STATUS.md`.

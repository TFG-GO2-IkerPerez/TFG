# Mejoras y riesgos

## Mejoras inmediatas

- afinar `voice-gateway-hw` y `voice-gateway-hw-release`
- normalizar las variables `TFG_COLCON_*` para evitar warnings de Compose
- endurecer mas el pre-push si el tiempo lo permite
- revisar acciones GitHub antes de la deprecacion de Node 20

## Riesgos

- dependencias Unitree aun no probadas en build real aqui
- el perfil `hw` necesita prueba de red real
- la parte de hardware sigue por delante de los mocks del resto del equipo

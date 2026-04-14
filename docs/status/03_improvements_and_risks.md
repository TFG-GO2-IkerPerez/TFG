# Mejoras y riesgos

## Mejoras inmediatas

- comprobar CI con una PR real
- afinar `voice-gateway-hw`
- normalizar las variables `TFG_COLCON_*` para evitar warnings de Compose
- endurecer mas el pre-push si el tiempo lo permite

## Riesgos

- dependencias Unitree aun no probadas en build real aqui
- el perfil `hw` necesita prueba de red real
- falta abrir PR oficial y validar Actions/GHCR para completar el flujo dual
- la parte de hardware sigue por delante de los mocks del resto del equipo

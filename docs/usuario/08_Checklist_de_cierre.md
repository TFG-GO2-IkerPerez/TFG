# Checklist de cierre

## Antes de invitar profesores

- repo oficial publico y revisable
- `main` e `integration` protegidas
- CI de PR pasando
- GHCR publicando `integration` y `stable`
- README actualizado
- `docs/status/CURRENT_STATUS.md` actualizado
- `docs/usuario/05_Bloqueos_actuales.md` sin bloqueos criticos de repo

## Antes de validar hardware

- Ubuntu 22.04 nativo preparado
- Docker Engine y Compose instalados
- red Wi-Fi hacia robot comprobada
- `ROS_DOMAIN_ID` definido
- `network_mode: host` probado con perfil `hw`

## Antes de release

- tag `vX.Y.Z`
- imagen GHCR versionada
- rollback documentado
- demo smoke registrada

# Checklist de cierre

## Antes de revision externa o demostracion

- repo oficial publico y revisable
- `main` e `integration` protegidas con `PR + validate + 0 approvals`
- CI de PR pasando
- GHCR publicando `integration` y `stable`
- `README` y documentacion publica redactados en tono tecnico y estable
- validacion fria Windows registrada
- `stable` consumible desde GHCR desde un host limpio
- `docs/status/CURRENT_STATUS.md` actualizado
- `docs/usuario/05_Bloqueos_actuales.md` sin bloqueos criticos de acceso o consumo

## Antes de validar hardware

- Ubuntu 22.04 nativo preparado
- Docker Engine y Compose instalados
- `validate_ghcr_release.sh` ejecutado en host Ubuntu antes de `run_hw_release.sh`
- red Wi-Fi hacia robot comprobada
- `ROS_DOMAIN_ID` definido
- `network_mode: host` probado con perfil `hw-release`

## Antes de release

- tag `vX.Y.Z`
- imagen GHCR versionada
- rollback documentado
- demo smoke registrada

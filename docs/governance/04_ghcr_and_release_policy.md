# GHCR y política de releases

## Paquetes públicos

- `robot-base`
- `robot-unitree`
- `robot-app-dev`
- `robot-release`

Estos paquetes están reservados para consumo estable desde host limpio y demostraciones.

## Paquetes internos

- `robot-base-internal`
- `robot-unitree-internal`
- `robot-app-dev-internal`
- `robot-release-internal`

Estos paquetes se usan para CI, laboratorio y trazabilidad privada.

## Tags oficiales

- públicos:
  - `stable`
  - `vX.Y.Z`
- internos:
  - `integration`
  - `sha-<commit>`

## Reglas

- no usar `latest`
- `validate_ghcr_release` usa `stable` por defecto salvo override explícito
- `main` publica `stable` en paquetes públicos y `sha-*` en paquetes internos
- `integration` publica `integration` y `sha-*` en paquetes internos
- los tags `vX.Y.Z` se publican en los paquetes públicos

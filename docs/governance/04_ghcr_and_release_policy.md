# GHCR y politica de releases

## Tags oficiales

- `integration`
- `stable`
- `sha-<commit>`
- `vX.Y.Z`

## Politica de visibilidad

- `stable` es el canal canonico de consumo para demos, validacion desde host limpio y uso estable
- `integration` y `sha-*` se mantienen privados por defecto
- `vX.Y.Z` puede hacerse publico cuando represente una entrega o demostracion externa

## Reglas

- no usar `latest`
- cada imagen publicada debe ser trazable
- `sha-*` es la referencia exacta de rollback
- `validate_ghcr_release` usa `stable` por defecto salvo override explicito

## Imagenes

- `robot-base`
- `robot-unitree`
- `robot-app-dev`
- `robot-release`

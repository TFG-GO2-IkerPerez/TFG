# Protecciones y review

## Politica objetivo

Para `main` e `integration`:

- sin push directo
- PR obligatorio
- al menos una aprobacion
- checks obligatorios
- sin force push
- sin delete de rama
- `dismiss stale approvals`
- merge por `squash`

## Review minima

Toda PR debe validar:

- contratos
- docs
- pruebas Python
- build Docker relevante

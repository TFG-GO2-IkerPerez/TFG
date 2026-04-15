# Protecciones y review

## Politica vigente

Para `main` e `integration`:

- sin push directo
- PR obligatorio
- check obligatorio `validate`
- `required_approving_review_count = 0`
- sin force push
- sin delete de rama
- `dismiss stale approvals`
- merge por `squash`

## Criterio

El repositorio opera en modo de mantenimiento principal por una sola persona. Por eso se exige control de cambios mediante PR y CI, pero no se fuerza una aprobacion humana adicional que hoy no existe de forma estable.

## Review minima

Toda PR debe validar:

- contratos e interfaces afectadas
- documentacion operativa afectada
- pruebas Python relevantes
- build Docker o Compose relevante

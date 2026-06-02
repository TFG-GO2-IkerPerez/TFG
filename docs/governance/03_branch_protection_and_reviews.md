# Protecciones y review

## Politica vigente

Para `main`:

- sin push directo
- PR obligatorio
- check obligatorio `validate`
- `required_approving_review_count = 0`
- sin force push
- sin delete de rama
- `dismiss stale approvals`
- merge commit y rebase merge permitidos para preservar commits de ramas
  desarrolladas
- squash permitido solo para PRs triviales o con commits ruidosos

## Criterio

El flujo real es de mantenedor principal unico con revisores academicos externos. Por eso se exige control de cambios mediante PR y CI, pero no se fuerza una aprobacion humana adicional que hoy no existe de forma estable.

## Review minima

Toda PR debe validar:

- contratos e interfaces afectadas
- documentacion operativa afectada
- pruebas Python relevantes
- build Docker o Compose relevante

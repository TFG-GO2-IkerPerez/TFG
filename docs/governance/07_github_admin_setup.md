# Configuracion GitHub del repo oficial

## Objetivo

Aplicar una configuracion repetible al repo `TFG-GO2-IkerPerez/TFG` sin guardar tokens en el repositorio.

## Prerrequisitos

- GitHub CLI instalado
- sesion autenticada con permisos de administracion sobre el repo

```powershell
gh auth login
gh auth status
```

## Politicas aplicadas

- issues activadas
- projects activados
- wiki desactivada
- delete branch on merge activado
- merge commit activado
- rebase merge activado
- squash merge activado solo como opcion para PRs triviales o con commits
  ruidosos
- labels base creadas o actualizadas
- `main` e `integration` protegidas
- PR obligatorio
- `required_approving_review_count = 0`
- approvals obsoletas descartadas tras nuevos commits
- check obligatorio: `validate`
- force-push bloqueado
- borrado de rama bloqueado

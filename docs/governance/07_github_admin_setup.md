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

Si `gh` no existe en Windows y `winget` tampoco esta disponible, instalar GitHub CLI con el instalador oficial o con el gestor de paquetes disponible en esa maquina. No guardar tokens en el repo.

## Dry-run

```powershell
.\scripts\configure_github_repo.ps1
```

## Aplicar cambios

```powershell
.\scripts\configure_github_repo.ps1 -Apply
```

En Linux:

```bash
./scripts/configure_github_repo.sh TFG-GO2-IkerPerez/TFG apply
```

## Politicas aplicadas

- issues activadas
- projects activados
- wiki desactivada
- delete branch on merge activado
- solo squash merge
- labels base creadas o actualizadas
- `main` e `integration` protegidas
- PR obligatorio
- `required_approving_review_count = 0`
- approvals obsoletas descartadas tras nuevos commits
- check obligatorio: `validate`
- force-push bloqueado
- borrado de rama bloqueado

## Bloqueos conocidos

Si `gh` no esta instalado o no hay permisos de admin, esta configuracion queda como paso manual pendiente.

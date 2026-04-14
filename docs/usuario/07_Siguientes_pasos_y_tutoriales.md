# Siguientes pasos y tutoriales

## Ahora

1. revisar `gh pr checks 1 --repo TFG-GO2-IkerPerez/TFG`
2. si la PR `#1` queda verde, decidir cuando quitar el draft y pasarla a `ready`
3. hacer merge a `integration`
4. validar GHCR tras `integration`
5. promover `integration -> main`
6. validar GHCR tras `main`
7. limpiar la carpeta accidental `C:\TFG\LOCAL` sin tocar `C:\TFG\LOCAL\LOCALTFG`
8. usar `.\scripts\docker_image_inventory.ps1` cuando se reconstruyan imagenes y `.\scripts\prune_tfg_docker_artifacts.ps1` si quedan residuos `<none>`

## Despues

1. invitar profesores solo cuando `integration` sea estable
2. preparar Ubuntu 22.04 nativo para `hw`
3. cerrar contratos con vision, brazo y orquestacion
4. preparar primer tag `v0.1.0` cuando haya demo estable
5. endurecer `main` a 1 aprobacion obligatoria cuando exista al menos un segundo revisor humano

## Si hace falta automatizar GitHub

Ruta recomendada:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" auth status
```

No guardar tokens en el repositorio.

Con la autenticacion ya resuelta:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" pr checks 1 --repo TFG-GO2-IkerPerez/TFG
& "C:\Program Files\GitHub CLI\gh.exe" pr ready 1 --repo TFG-GO2-IkerPerez/TFG
& "C:\Program Files\GitHub CLI\gh.exe" pr merge 1 --repo TFG-GO2-IkerPerez/TFG --squash --delete-branch=false
.\scripts\configure_github_repo.ps1 -Apply
```

## Si Docker deja de responder en Windows

Comprobacion minima:

```powershell
docker info
```

Si falla contra `dockerDesktopLinuxEngine`, reabrir Docker Desktop o reiniciar su backend Linux antes de repetir:

```powershell
.\scripts\validate_repo.ps1
```

## Si Docker deja residuos del proyecto

Inventario:

```powershell
.\scripts\docker_image_inventory.ps1
```

Poda selectiva:

```powershell
.\scripts\prune_tfg_docker_artifacts.ps1
```

Reconstruccion cerrando el stack TFG:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```

# Siguientes pasos y tutoriales

## Ahora

1. verificar desde GitHub que los workflows de `integration` y `main` ya terminaron en verde
2. si quieres inspeccionar paquetes GHCR desde CLI, renovar `gh auth login` con scope `read:packages`
3. recuperar Docker Desktop local y repetir `.\scripts\validate_repo.ps1` si quieres validacion end-to-end tambien en esta sesion
4. limpiar la carpeta accidental `C:\TFG\LOCAL` sin tocar `C:\TFG\LOCAL\LOCALTFG`
5. usar `.\scripts\docker_image_inventory.ps1` cuando se reconstruyan imagenes y `.\scripts\prune_tfg_docker_artifacts.ps1` si quedan residuos `<none>`

## Despues

1. invitar profesores cuando quieras abrir revision externa del repo estable
2. preparar Ubuntu 22.04 nativo para `hw`
3. cerrar contratos con vision, brazo y orquestacion
4. endurecer `main` a 1 aprobacion obligatoria cuando exista al menos un segundo revisor humano
5. preparar primer tag `v0.1.0` cuando haya demo estable

## Si hace falta automatizar GitHub

Ruta recomendada:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" auth status
```

No guardar tokens en el repositorio.

Con la autenticacion ya resuelta:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" run list --repo TFG-GO2-IkerPerez/TFG --limit 6
& "C:\Program Files\GitHub CLI\gh.exe" pr list --repo TFG-GO2-IkerPerez/TFG --state all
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

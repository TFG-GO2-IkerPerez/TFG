# Siguientes pasos y tutoriales

## Ahora

1. ejecutar `.\scripts\create_bootstrap_pr.ps1 -Draft`
2. revisar que Actions pase en la PR
3. cambiar el repo oficial a publico para habilitar branch protection real en la org free
4. ejecutar `.\scripts\configure_github_repo.ps1 -Apply`
5. hacer merge a `integration`
6. validar GHCR tras `integration`
7. promover `integration -> main`
8. validar GHCR tras `main`
9. limpiar la carpeta accidental `C:\TFG\LOCAL` sin tocar `C:\TFG\LOCAL\LOCALTFG`
10. usar `.\scripts\docker_image_inventory.ps1` cuando se reconstruyan imagenes y `.\scripts\prune_tfg_docker_artifacts.ps1` si quedan residuos `<none>`

## Despues

1. invitar profesores solo cuando `integration` sea estable
2. preparar Ubuntu 22.04 nativo para `hw`
3. cerrar contratos con vision, brazo y orquestacion
4. preparar primer tag `v0.1.0` cuando haya demo estable

## Si hace falta automatizar GitHub

Ruta recomendada:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" auth status
```

No guardar tokens en el repositorio.

Con la autenticacion ya resuelta:

```powershell
.\scripts\create_bootstrap_pr.ps1 -Draft
.\scripts\configure_github_repo.ps1 -Apply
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

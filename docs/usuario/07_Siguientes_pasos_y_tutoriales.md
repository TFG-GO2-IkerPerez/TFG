# Siguientes pasos y tutoriales

## Ahora

1. verificar desde GitHub que los workflows de `integration` y `main` ya terminaron en verde
2. si GHCR responde `unauthorized`, decidir entre hacer publicos los paquetes o renovar `gh auth login` con scope `read:packages` y autenticar `docker login ghcr.io`
3. inventariar el estado Docker del proyecto con `.\scripts\docker_image_inventory.ps1`
4. ejecutar reset frio TFG con `.\scripts\cold_reset_tfg_docker.ps1`
5. repetir `.\scripts\validate_repo.ps1`
6. validar consumo desde GHCR con `.\scripts\validate_ghcr_release.ps1` o `./scripts/validate_ghcr_release.sh`
7. limpiar la carpeta accidental `C:\TFG\LOCAL` sin tocar `C:\TFG\LOCAL\LOCALTFG`
8. guardar inventario final y comprobar que los 4 volumenes TFG se recrean de forma controlada

## Despues

1. invitar profesores cuando quieras abrir revision externa del repo estable
2. preparar Ubuntu 22.04 nativo para `hw`
3. cerrar contratos con vision, brazo y orquestacion
4. endurecer `main` a 1 aprobacion obligatoria cuando exista al menos un segundo revisor humano
5. preparar primer tag `v0.1.0` cuando haya demo estable
6. registrar la primera prueba real de `hw-release` con `Go2W + D1`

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

## Si GHCR responde `unauthorized`

Opcion A, recomendada para consumo estable sin credenciales:

- hacer publicos en GHCR los paquetes `robot-base`, `robot-unitree`, `robot-app-dev` y `robot-release`

Opcion B, si quieres mantenerlos privados:

```powershell
& "C:\Program Files\GitHub CLI\gh.exe" auth refresh -s read:packages
$ghUser = & "C:\Program Files\GitHub CLI\gh.exe" api user --jq .login
& "C:\Program Files\GitHub CLI\gh.exe" auth token | docker login ghcr.io -u $ghUser --password-stdin
```

En Unix:

```bash
gh auth refresh -s read:packages
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
```

## Si quieres validar consumo desde GHCR

Windows:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_repo.ps1
.\scripts\validate_ghcr_release.ps1
```

Ubuntu:

```bash
./scripts/cold_reset_tfg_docker.sh
./scripts/validate_ghcr_release.sh
```

Ubuntu `hw` con imagen publicada:

```bash
./scripts/run_hw_release.sh
```

## Si Docker deja de responder en Windows

Comprobacion minima:

```powershell
docker info
```

Si falla contra `dockerDesktopLinuxEngine`, reabrir Docker Desktop o reiniciar su backend Linux antes de repetir:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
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

Reset frio TFG:

```powershell
.\scripts\cold_reset_tfg_docker.ps1
```

Reconstruccion cerrando el stack TFG:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```

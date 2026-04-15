# Siguientes pasos y tutoriales

## Ahora

1. comprobar inventario del proyecto con `.\scripts\docker_image_inventory.ps1`
2. ejecutar reset frio con `.\scripts\cold_reset_tfg_docker.ps1`
3. repetir `.\scripts\validate_repo.ps1`
4. dejar `stable` accesible para consumo desde host limpio
5. validar consumo desde GHCR con `.\scripts\validate_ghcr_release.ps1` o `./scripts/validate_ghcr_release.sh`
6. preparar Ubuntu 22.04 nativo para `hw`

## Si quieres dejar `stable` accesible sin credenciales

Ruta recomendada en GitHub, segun la documentacion oficial de paquetes:

1. abrir la organizacion `TFG-GO2-IkerPerez`
2. entrar en `Packages`
3. abrir cada paquete `robot-base`, `robot-unitree`, `robot-app-dev` y `robot-release`
4. abrir `Package settings`
5. en `Danger Zone`, usar `Change visibility`
6. marcar `Public` para el canal que se quiera consumir sin login

Nota importante:

- en GitHub Container Registry, un paquete publico se puede descargar sin autenticacion
- una vez un paquete pasa a `Public`, no puede volver a `Private`

## Si prefieres mantener GHCR privado

En ese caso cada host que consuma la imagen debe autenticarse.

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

## Si quieres arrancar hardware en Ubuntu nativo

```bash
./scripts/run_hw_release.sh
```

Antes de ese paso:

- comprobar `docker info`
- revisar `ROS_DOMAIN_ID`
- comprobar la red Wi-Fi hacia el robot
- validar primero `validate_ghcr_release.sh`

## Si Docker deja de responder en Windows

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

Reconstruccion cerrando el stack TFG:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```

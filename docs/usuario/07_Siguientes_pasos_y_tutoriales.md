# Siguientes pasos y tutoriales

## Ahora

1. comprobar inventario del proyecto con `.\scripts\docker_image_inventory.ps1`
2. ejecutar reset frío con `.\scripts\cold_reset_tfg_docker.ps1`
3. repetir `.\scripts\validate_repo.ps1`
4. renovar `gh` con `read:packages` si hace falta inspeccionar GHCR o autenticar `docker login`
5. decidir si los paquetes públicos `robot-*` se dejan accesibles sin login para demos
6. validar consumo desde GHCR con `.\scripts\validate_ghcr_release.ps1` o `./scripts/validate_ghcr_release.sh`
7. preparar Ubuntu 22.04 nativo para `hw`

## Si necesitas renovar acceso GHCR con `gh`

Windows:

```powershell
gh auth refresh -s read:packages,write:packages
gh auth status -t
$ghUser = gh api user --jq .login
gh auth token | docker login ghcr.io -u "$ghUser" --password-stdin
```

Ubuntu:

```bash
gh auth refresh -s read:packages,write:packages
gh auth status -t
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
```

## Política real de paquetes GHCR

- `stable` y `vX.Y.Z` viven en los paquetes públicos:
  - `robot-base`
  - `robot-unitree`
  - `robot-app-dev`
  - `robot-release`
- `integration` y `sha-*` viven en los paquetes internos:
  - `robot-base-internal`
  - `robot-unitree-internal`
  - `robot-app-dev-internal`
  - `robot-release-internal`

No existe visibilidad pública por tag dentro del mismo paquete.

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

Reconstrucción cerrando el stack TFG:

```powershell
.\scripts\build_docker_stack.ps1 -StopComposeProject
```

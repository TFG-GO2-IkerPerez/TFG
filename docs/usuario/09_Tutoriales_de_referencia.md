# Tutoriales de referencia

## Bootstrap canonico de maquina nueva

### Windows + WSL2

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

### Ubuntu 22.04 nativo

```bash
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
./scripts/bootstrap_native_tfg.sh
```

Si `gh` no esta autenticado, el bootstrap abre `gh auth login` de forma interactiva.

## Login GHCR correcto

### Windows

```powershell
gh auth status
$ghUser = gh api user --jq .login
gh auth token | docker login ghcr.io -u "$ghUser" --password-stdin
```

### Bash o Ubuntu

```bash
gh auth status
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
```

## Validacion base del stack

### Windows

```powershell
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_repo.ps1
.\scripts\validate_ghcr_release.ps1
```

### Ubuntu

```bash
./scripts/cold_reset_tfg_docker.sh
./scripts/validate_repo.sh
./scripts/validate_ghcr_release.sh
```

## Campanas mock

### Windows

```powershell
.\scripts\run_mock_scenarios.ps1
.\scripts\run_mock_campaigns.ps1
```

### Ubuntu

```bash
./scripts/run_mock_scenarios.sh
./scripts/run_mock_campaigns.sh
```

## Que no hacer

- no exportar tokens GitHub en consola como camino principal de instalacion;
- no usar la contraseña web de GitHub para `docker login ghcr.io`;
- no guardar secretos en `.env` o en logs del bootstrap.

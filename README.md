# TFG Robot Go2W + D1

Proyecto de TFG orientado a control por voz, orquestacion ROS 2 e integracion progresiva con `Go2W + D1`.

## Entornos soportados

- `Windows + Docker Desktop + WSL2` para `dev`, `voice`, `sim`, `release` y auditoria
- `Ubuntu 22.04 nativo + Docker Engine/Compose` para el mismo flujo y, ademas, `hw` y `hw-release`
- `ROS 2 Humble + rmw_cyclonedds_cpp` como base ROS soportada

## Arranque recomendado

### Windows + WSL2

```powershell
$env:GH_TOKEN = "<tu_token>"
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

### Ubuntu 22.04 nativo

```bash
mkdir -p ~/TFG
cd ~/TFG
git clone https://github.com/TFG-GO2-IkerPerez/TFG.git
cd ~/TFG/TFG
git fetch origin
git checkout -B promote/dual-host-readiness origin/promote/dual-host-readiness
chmod +x ./scripts/*.sh
export GH_TOKEN="<tu_token>"
./scripts/bootstrap_native_tfg.sh
```

## Validacion diaria

### Stack del repo

Windows:

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
```

Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/validate_repo.sh
./scripts/validate_mock_campaigns.sh
./scripts/collect_diagnostics.sh
```

### Imagen publicada en GHCR

Windows:

```powershell
cd C:\TFG\TFG
.\scripts\cold_reset_tfg_docker.ps1
.\scripts\validate_ghcr_release.ps1
```

Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/cold_reset_tfg_docker.sh
./scripts/validate_ghcr_release.sh
```

### Hardware en Ubuntu nativo

```bash
cd ~/TFG/TFG
./scripts/run_hw_release.sh
```

## Flujo operativo

- `bootstrap_wsl_tfg` deja Windows y WSL2 listos en una sola pasada
- `bootstrap_native_tfg` deja preparado el host Ubuntu 22.04 nativo
- `bootstrap_ubuntu_ssh` prepara acceso remoto SSH basico en Ubuntu nativo cuando el host vaya a operarse desde otro PC
- `validate_repo` valida el stack local del repositorio
- `validate_mock_campaigns` ejecuta la pasada mock ampliada
- `validate_ghcr_release` valida la imagen publicada en GHCR
- `run_hw_release` queda reservado a Ubuntu 22.04 nativo con acceso al hardware real

## Estructura principal

```text
.github/              workflows, CODEOWNERS y plantillas
compose/              perfiles Compose del proyecto
deps/                 manifiestos versionados de dependencias externas
docker/               imagenes base, unitree, dev y release
docs/                 arquitectura, operaciones, estado, gobierno y guias de usuario
env/                  plantillas de entorno para hosts
ros2_ws/src/          paquetes ROS 2 del proyecto
scripts/              bootstrap, build, ejecucion y validacion
tests/                pruebas Python y smoke tests
tools/                utilidades internas
var/                  artefactos ignorados de diagnostico, bootstrap y campañas mock
```

## Documentacion

- indice general: [docs/README.md](docs/README.md)
- estado y roadmap: [docs/status/README.md](docs/status/README.md)
- validacion mock: [docs/operations/05_mock_validation.md](docs/operations/05_mock_validation.md)
- GHCR y plan de hardware: [docs/operations/07_ghcr_validation_and_hw_plan.md](docs/operations/07_ghcr_validation_and_hw_plan.md)
- inventario Ubuntu nativo: [docs/operations/08_ubuntu_native_stack_inventory.md](docs/operations/08_ubuntu_native_stack_inventory.md)
- guia Windows + WSL2: [docs/usuario/11_Windows_WSL2_ROS_GUI.md](docs/usuario/11_Windows_WSL2_ROS_GUI.md)
- guia Ubuntu 22.04 nativo: [docs/usuario/10_Ubuntu_22_04_Desktop_nativo.md](docs/usuario/10_Ubuntu_22_04_Desktop_nativo.md)
- acceso remoto SSH: [docs/usuario/12_Acceso_remoto_SSH.md](docs/usuario/12_Acceso_remoto_SSH.md)

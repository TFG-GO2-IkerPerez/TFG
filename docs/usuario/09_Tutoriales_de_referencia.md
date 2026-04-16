# Tutoriales de referencia

## Bootstrap canónico de máquina nueva

### Windows + WSL2

```powershell
$env:GH_TOKEN='<tu_token>'
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

### Ubuntu 22.04 nativo

```bash
cd ~/TFG/TFG
chmod +x ./scripts/*.sh
export GH_TOKEN='<tu_token>'
./scripts/bootstrap_native_tfg.sh
```

## Login GHCR correcto

### Windows

```powershell
gh auth status -t
$ghUser = gh api user --jq .login
gh auth token | docker login ghcr.io -u "$ghUser" --password-stdin
```

### Bash o Ubuntu

```bash
gh auth status -t
gh auth token | docker login ghcr.io -u "$(gh api user --jq .login)" --password-stdin
```

## Validación base del stack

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

## Campañas mock

Ruta mínima:

```powershell
.\scripts\run_mock_scenarios.ps1
```

Ruta ampliada:

```powershell
.\scripts\run_mock_campaigns.ps1
```

Equivalentes Bash:

```bash
./scripts/run_mock_scenarios.sh
./scripts/run_mock_campaigns.sh
```

## Inventario, doctor y bundle

### Windows

```powershell
.\scripts\inventory_tfg_stack.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### Ubuntu

```bash
./scripts/inventory_tfg_stack.sh
./scripts/doctor_tfg_host.sh
./scripts/collect_diagnostics.sh
```

## Auditoría Ubuntu nativa

```bash
./scripts/check_ubuntu_prereqs.sh
./scripts/doctor_ubuntu_host.sh
./scripts/collect_ubuntu_audit_bundle.sh
```

## Estrategia Windows frente a ROS gráfico

- Windows + WSL2 ya es ruta canónica para mock, voz, `rviz2` y Gazebo temprano.
- Ubuntu 22.04 nativo sigue siendo la referencia para DDS, robot real y cierre de laboratorio.
- No se adopta una VM adicional como solución principal mientras WSLg funcione bien.
- El objetivo es que ambos hosts compartan el mismo repo, los mismos scripts y el mismo contrato operativo.

## DDS por Wi-Fi

```bash
echo "$ROS_DOMAIN_ID"
echo "$RMW_IMPLEMENTATION"
echo "$CYCLONEDDS_URI"
ip -brief addr
ip route
ros2 multicast receive
ros2 multicast send
sudo ufw status
python3 tools/network/render_cyclonedds_config.py --interface <tu-interfaz-real> --output ~/cyclonedds.xml --overwrite
export CYCLONEDDS_URI="file://$HOME/cyclonedds.xml"
```

## Qué no hacer

- no usar la contraseña web de GitHub para `docker login ghcr.io`
- no guardar tokens en `.env`
- no tratar Windows como host homologado para `hw-release`
- no depender de `/api/health` como única validación del stack

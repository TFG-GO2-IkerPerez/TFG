# Windows + WSL2 + ROS GUI

## Objetivo

Dejar Windows listo para trabajar ya con:

- Docker Desktop para el stack contractual y release,
- Ubuntu sobre WSL2 para shell Linux y ROS visual,
- `rviz2`, Gazebo y utilidades graficas sin esperar al dual boot,
- una ruta de auditoria reproducible.

## Camino corto recomendado

Si la maquina ya tiene Docker Desktop, WSL2 y `Ubuntu-22.04`:

```powershell
$env:GH_TOKEN = "<tu_token>"
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Ese wrapper:

- fija `Ubuntu-22.04` como distro objetivo,
- fuerza integracion WSL de Docker Desktop,
- reinicia Docker Desktop si hace falta,
- entra en WSL,
- ejecuta el bootstrap unificado,
- detecta y fija la dGPU NVIDIA en `~/.config/tfg/wsl.graphics.env` cuando esta disponible,
- deja logs por fase en `var/bootstrap_logs`.

## Comprobacion rapida del host

```powershell
wsl -l -v
cd C:\TFG\TFG
.\scripts\doctor_wsl_graphics.ps1 -Distro Ubuntu-22.04
```

Artefactos esperados:

- `var/host_audit/latest/wsl_graphics_summary.json`
- `var/host_audit/latest/wsl_graphics_summary.txt`

## Estado real de la GPU en esta maquina

Comprobado el **2026-04-16**:

- Windows detecta la `NVIDIA GeForce RTX 4060 Laptop GPU` con `nvidia-smi`
- Docker Desktop expone runtime `nvidia` y acepta `docker run --gpus all ... nvidia-smi`
- WSL2 tambien detecta la RTX 4060 con `nvidia-smi`
- WSLg, tal como arranca ahora, usa por defecto `D3D12 (AMD Radeon(TM) Graphics)` para OpenGL
- si se exporta `MESA_D3D12_DEFAULT_ADAPTER_NAME='GeForce RTX 4060 Laptop GPU'`, `glxinfo -B` pasa a renderizar sobre la NVIDIA
- `rviz2` llega a arrancar con OpenGL 4.2 sobre la NVIDIA usando esa variable

En otras palabras: la NVIDIA esta disponible y usable, pero no es el adaptador grafico por defecto dentro de WSLg en esta maquina hibrida.

## Como forzar la NVIDIA en WSL

```bash
export MESA_D3D12_DEFAULT_ADAPTER_NAME='GeForce RTX 4060 Laptop GPU'
gazebo
rviz2
gz sim
```

Si quieres dejarlo versionado como referencia local del host:

```bash
cp /mnt/c/TFG/TFG/env/wsl.graphics.env.example ~/.config/tfg/wsl.graphics.env
```

## Flujo diario recomendado

### Validacion contractual en Windows

```powershell
cd C:\TFG\TFG
.\scripts\down_tfg_stack.ps1
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\doctor_tfg_host.ps1
.\scripts\collect_diagnostics.ps1
```

### ROS visual en WSL

```bash
cd /mnt/c/TFG/TFG
./scripts/doctor_wsl_graphics.sh
./scripts/doctor_ros_graphics.sh
rviz2
gz sim
```

Si `gz sim` no existe pero `gazebo` si:

```bash
gazebo
```

## Que se considera ready en Windows

- Docker Desktop operativo
- `validate_repo.ps1` en verde
- `validate_mock_campaigns.ps1` en verde
- `doctor_tfg_host.ps1` y `collect_diagnostics.ps1` generando evidencia
- WSL2 con `Ubuntu-22.04` listo
- `doctor_wsl_graphics.sh` sin fallos duros
- `doctor_ros_graphics.sh` sin fallos duros
- `rviz2` arrancando

## Limites reales

- Para `mock`, simulacion temprana y ROS visual, WSL2 es suficiente.
- Para hardware real, DDS de laboratorio y cierre final de `hw-release`, Ubuntu nativo sigue siendo la referencia mas robusta.
- Si el robot real termina funcionando bien desde WSL2, se podra usar, pero no debe darse por homologado hasta probarlo.

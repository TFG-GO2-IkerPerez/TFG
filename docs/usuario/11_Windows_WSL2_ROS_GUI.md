# Windows + WSL2 + Docker Desktop

## Alcance

Esta guia aplica solo a la ruta Windows.

- Docker Desktop lleva el backend contractual de contenedores.
- Ubuntu sobre WSL2 lleva la shell Linux y el bloque ROS visual.
- La Ubuntu nativa nueva tiene su propia guia en [10_Ubuntu_22_04_Desktop_nativo.md](10_Ubuntu_22_04_Desktop_nativo.md).

## Flujo de compatibilidad Windows/WSL2

Esta guia conserva la ruta Windows/WSL2 como cliente/legado y referencia
historica para compatibilidad. Ubuntu 22.04 nativo es el entorno canonico del
proyecto y la unica referencia para release, laboratorio y hardware real.

1. abrir PowerShell en `C:\TFG\TFG`;
2. ejecutar `.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04`;
3. completar `gh auth login` si el bootstrap lo pide;
4. abrir la distro WSL;
5. validar dentro de WSL con `./scripts/doctor_bootstrap_ready.sh`.

## Comando principal

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Ese wrapper:

- valida WSL2 y Docker Desktop;
- entra en la distro objetivo;
- ejecuta el bootstrap Linux del repo;
- intenta dejar WSLg listo para ROS visual;
- deja logs en `var/bootstrap_logs`.

## Distro recomendada

- `Ubuntu-22.04` es la opcion historica de compatibilidad para mantener paridad con ROS Humble.
- `Ubuntu` 24.04 en WSL puede servir para GUI y simulacion acotada, pero no es la referencia publica ni canonica del proyecto.

## Validacion corta en WSL

Dentro de WSL:

```bash
cd /mnt/c/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

Si quieres anadir tambien la pasada mock:

```bash
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## Validacion contractual en Windows

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
```

## GPU y ROS visual

Si WSLg no escoge la GPU esperada, el bootstrap intenta fijar la preferencia grafica en `~/.config/tfg/wsl.graphics.env`.

Comprobacion rapida dentro de WSL:

```bash
rviz2
gz sim
```

Si `gz sim` no existe pero `gazebo` si:

```bash
gazebo
```

## Que se considera ready

- Docker Desktop operativo;
- `bootstrap_wsl_tfg.ps1` completado;
- `gh auth status` correcto;
- `./scripts/doctor_bootstrap_ready.sh` en verde o solo con `WARN` asumibles;
- `validate_repo.ps1` en verde;
- `rviz2` arrancando;
- Gazebo disponible si el host lo trae instalado.

## Limites de esta ruta

- Windows + WSL2 queda limitado a cliente/legado, acceso remoto, GUI/visor y compatibilidad acotada de `dev`, `voice` y `sim`.
- `release`, `hw` y `hw-release` se preparan y validan en Ubuntu 22.04 nativo; WSL2 no es una referencia de release ni de hardware.

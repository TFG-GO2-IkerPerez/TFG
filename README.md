# TFG Robot Go2W + D1

Proyecto de TFG orientado a control por voz, orquestacion ROS 2 e integracion progresiva con `Go2W + D1`.

## Interfaz principal

La UI principal del producto es el **Centro de Control** (`/control`, puerto
8010, icono de escritorio `V2 00 Centro de Control`), valida tanto para
simulacion como para robot real seguro. Se arranca con
`./scripts/tfg_control_center.sh` y ofrece voz/texto, cola de ordenes,
parada de emergencia, tests y evidencias desde una sola pantalla. El panel
`/demo` (puerto 8000) queda como panel HRI avanzado interno, no como interfaz
principal. Guia de uso: `docs/usuario/36_Centro_Control_TFG.md`.

Seguridad: ningun LLM controla ROS (parser cerrado, 23 acciones auditadas). En
simulacion la velocidad pasa por una cadena fail-closed
`/cmd_vel -> nav2_collision_monitor -> /cmd_vel_safe` (el robot solo escucha
`/cmd_vel_safe`) y un filtro keepout de costmap replica el geofence dentro de
Nav2. El robot real arranca en `HARDWARE_SAFE_LAB` (solo lectura/parada) y todo
movimiento real esta gated por flags y validacion presencial.

## Modelo de repos

`TFG` es el repositorio canonico del proyecto. Todo el codigo, scripts,
configuracion reproducible y documentacion publica se mantienen aqui.

El material local no publicable queda fuera del repositorio mediante
`.gitignore`: credenciales, logs, bags, caches, indices de herramientas,
sesiones privadas y artefactos generados.

## Entornos soportados

- `Windows + Docker Desktop + WSL2` para `dev`, `voice`, `sim`, `release` y auditoria
- `Ubuntu 22.04 nativo + Docker Engine/Compose` para el mismo flujo y, ademas, `hw` y `hw-release`
- `ROS 2 Humble + rmw_cyclonedds_cpp` como base ROS soportada

## Arranque recomendado

### Ubuntu 22.04 nativo

Prepara dos lanzadores:

```powershell
Copy-Item .\scripts\usb\tfg-cold-ssh.sh $env:USERPROFILE\Desktop\tfg-cold-ssh.sh
Copy-Item .\scripts\usb\tfg-cold-start-v2.sh $env:USERPROFILE\Desktop\tfg-cold-start-v2.sh
```

1. ejecuta `tfg-cold-ssh.sh` localmente en la Ubuntu nueva;
2. entra por SSH desde tu PC;
3. ejecuta `bash ~/tfg-cold-start-v2.sh`;
4. completa `gh auth login` cuando se pida;
5. valida con `./scripts/doctor_bootstrap_ready.sh`.

Rutina diaria en la Ubuntu ya preparada:

```bash
cd ~/TFG/TFG
./scripts/update_host_repos.sh
./scripts/doctor_bootstrap_ready.sh
source ./scripts/source_ros_env.sh
```

El cold-start clona o actualiza solo este repositorio oficial y ejecuta el
bootstrap comun desde `~/TFG/TFG`.

### Windows + WSL2

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

## Validacion diaria

Windows:

```powershell
cd C:\TFG\TFG
.\scripts\validate_repo.ps1
.\scripts\validate_mock_campaigns.ps1
.\scripts\collect_diagnostics.ps1
```

WSL o Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
./scripts/doctor_bootstrap_ready.sh --with-mock
```

## Estructura principal

```text
.github/              workflows, CODEOWNERS y plantillas
compose/              perfiles Compose del proyecto
deps/                 manifiestos versionados de dependencias externas
docker/               imagenes base, unitree, dev y release
docs/                 arquitectura, operaciones, estado, gobierno y guias publicas
env/                  plantillas de entorno para hosts
ros2_ws/src/          paquetes ROS 2 del proyecto
scripts/              bootstrap, build, ejecucion y validacion comunes
tests/                pruebas Python y smoke tests
tools/                utilidades internas comunes
var/                  artefactos ignorados de diagnostico, bootstrap y campanas mock
```

Los entrypoints publicos de `scripts/` se mantienen estables por compatibilidad. La clasificacion operativa vive en [scripts/README.md](scripts/README.md).

## Documentacion

- indice general: [docs/README.md](docs/README.md)
- estado y roadmap: [docs/status/README.md](docs/status/README.md)
- instalacion: [docs/operations/01_installation.md](docs/operations/01_installation.md)
- inventario Ubuntu nativo: [docs/operations/08_ubuntu_native_stack_inventory.md](docs/operations/08_ubuntu_native_stack_inventory.md)
- guia Ubuntu 22.04 nativo: [docs/usuario/10_Ubuntu_22_04_Desktop_nativo.md](docs/usuario/10_Ubuntu_22_04_Desktop_nativo.md)
- guia Windows + WSL2: [docs/usuario/11_Windows_WSL2_ROS_GUI.md](docs/usuario/11_Windows_WSL2_ROS_GUI.md)
- acceso remoto SSH: [docs/usuario/12_Acceso_remoto_SSH.md](docs/usuario/12_Acceso_remoto_SSH.md)
- uso diario ROS/Gazebo/rosbag: [docs/usuario/13_ROS2_Gazebo_rosbag.md](docs/usuario/13_ROS2_Gazebo_rosbag.md)
- nav2 y simulacion local: [docs/usuario/14_Nav2_y_simulacion_local.md](docs/usuario/14_Nav2_y_simulacion_local.md)
- entrega tecnica: [docs/entrega/00_Indice_memoria_TFG_HRI.md](docs/entrega/00_Indice_memoria_TFG_HRI.md)
- higiene del repo publico: [docs/governance/10_public_repo_hygiene.md](docs/governance/10_public_repo_hygiene.md)

Antes de invitar revisores externos:

```bash
make repo-audit
git status --short
```

# Ubuntu 22.04 Desktop nativo

## Alcance

Esta guia es solo para una **Ubuntu 22.04 nueva** que aun no tiene el stack del proyecto.

Si vas a trabajar en **Windows + WSL2 + Docker Desktop**, usa la guia separada:

- [11_Windows_WSL2_ROS_GUI.md](11_Windows_WSL2_ROS_GUI.md)

## Regla de host

- la administracion diaria del host se puede hacer por SSH;
- la GUI oficial del proyecto (`rviz2`, `gazebo`, `gz sim`) se usa **localmente en Ubuntu**, no por SSH;
- la base fria oficial son dos scripts versionados en `base fria/`;
- despues de clonar los repos, manda el orquestador caliente `scripts/tfg_ubuntu_workstation.sh`.

## Fase 1. Cold SSH

### Preparar la carpeta `base fria` en Windows

```powershell
cd C:\TFG\TFG
.\scripts\export_base_fria.ps1
```

Copia `C:\TFG\base fria` a un USB o a la Ubuntu nueva.

### Ejecutar `00-preparar-acceso.sh` en la Ubuntu nueva

Con el pendrive conectado:

```bash
bash "/media/$USER/<nombre-del-pendrive>/base fria/00-preparar-acceso.sh"
```

Ese script deja solo la capa minima de acceso:

- `openssh-server`
- `ufw`
- Tailscale instalado
- clave publica SSH si la pegas
- `PasswordAuthentication yes` temporal
- `PermitRootLogin no`
- `AllowUsers <tu_usuario>`
- resumen con IP LAN y fingerprint SSH

Tailscale no bloquea el flujo:

- con `TAILSCALE_AUTHKEY`, intenta login automatico;
- sin auth key, Enter lo salta y deja `PENDING`;
- escribiendo `login`, abre URL interactiva con timeout.

## Fase 2. Bootstrap del host

### Entrar por SSH desde Windows

```powershell
ssh <usuario_ubuntu>@<ip-lan>
```

Si Windows avisa que la identidad del host ha cambiado:

```powershell
ssh-keygen -R <ip-del-host>
ssh <usuario_ubuntu>@<ip-del-host>
```

### Lanzar `01-instalar-stack-tfg.sh`

Desde donde tengas la carpeta `base fria` en Ubuntu:

```bash
bash "base fria/01-instalar-stack-tfg.sh"
```

Si ya existe en la ruta exportada:

```bash
bash "$HOME/TFG/base fria/01-instalar-stack-tfg.sh"
```

### Completar `gh auth login`

Cuando el script llegue al login:

- introduce tu `login` de GitHub si quieres validarlo;
- pega tu PAT en entrada oculta;
- usa preferentemente un token clasico con `repo`, `read:org` y `gist`;
- si tambien vas a consumir GHCR, anade `read:packages`;
- pulsa Enter cuando el script pida confirmacion.

### Validacion corta al terminar

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

Ese comando debe cerrar al menos con `PASS` o, si estas levantando servicios opcionales aparte, con `WARN` explicable.

## Fase 3. Actualizacion y doctor diario

La rutina corta para una Ubuntu ya preparada es:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh validate
```

Si quieres anadir tambien la pasada mock:

```bash
./scripts/doctor_bootstrap_ready.sh --with-mock
```

Ese wrapper agrupa:

- `doctor_ssh_access.sh`
- `doctor_ubuntu_host.sh`
- `doctor_ros_graphics.sh`
- `collect_ubuntu_audit_bundle.sh`
- `validate_mock_campaigns.sh` solo con `--with-mock`

## Fase 4. Uso local ROS

La shell correcta para ROS en Ubuntu nativo es:

```bash
cd ~/TFG/TFG
source ./scripts/source_ros_env.sh
```

Con esa shell ya cargada:

```bash
rviz2
gz sim
gazebo
ros2 bag --help
```

Para `rosbag2`, usa los helpers publicos:

```bash
./scripts/rosbag_record.sh --label demo /chatter
./scripts/rosbag_info.sh var/rosbags/<bag>
./scripts/rosbag_play.sh var/rosbags/<bag>
```

La guia diaria corta de ROS, Gazebo y rosbag queda en:

- [13_ROS2_Gazebo_rosbag.md](13_ROS2_Gazebo_rosbag.md)

## Que hace el orquestador caliente

El flujo frio no debe absorber logica pesada. Una vez clonado el repo, se usa:

```bash
cd ~/TFG/TFG
./scripts/tfg_ubuntu_workstation.sh setup
./scripts/tfg_ubuntu_workstation.sh validate
./scripts/tfg_ubuntu_workstation.sh smoke --headless
```

`setup`:

- instala la base APT comun del host;
- configura Tailscale si hay auth key o login interactivo;
- prepara NVIDIA de forma segura sin tocar GRUB ni reiniciar;
- instala ROS/Gazebo/Nav2/MoveIt/ArUco;
- instala launchers de escritorio;
- prepara DDS de laboratorio;
- exporta `~/TFG/base fria`.

`validate` ejecuta doctors. `smoke` ejecuta rosbag, ArUco, MoveIt, Nav2 headless y el banco integrado voz + Gazebo/Nav2 + interfaces visuales mock.

El modo GUI solo se usa localmente:

```bash
./scripts/tfg_ubuntu_workstation.sh smoke --gui-local
```

Para la demostracion integrada de voz, RViz y Gazebo, permite una vez el descubrimiento CycloneDDS por la interfaz activa y crea los lanzadores visuales:

```bash
TFG_SUDO_PASSWORD='<password sudo>' ./scripts/configure_ros_sim_network.sh --auto
./scripts/install_v2_visualizacion_desktop.sh
```

El instalador crea iconos `V2 ...` directamente en el escritorio Ubuntu para abrir el panel de voz, TurtleBot3/Nav2, Gazebo y RViz con un escenario ya configurado. Tambien retira iconos antiguos de la pila anterior para evitar arrancar configuraciones obsoletas. La simulacion usa `ROS_DOMAIN_ID=42`; la configuracion de laboratorio/Go2 se carga aparte.

## Rutas que deben existir al terminar

```text
~/TFG/LOCAL/LOCALTFG
~/TFG/TFG
```

## Logs y resumenes

SSH frio:

```text
~/.local/state/tfg-cold-ssh/logs/
~/.local/state/tfg-cold-ssh/latest/tfg_cold_ssh_summary.txt
```

Cold start v2:

```text
~/.local/state/tfg-cold-stack/logs/
~/.local/state/tfg-cold-stack/latest/tfg_cold_stack_summary.txt
```

Orquestador caliente:

```text
~/TFG/TFG/var/workstation_logs/
~/TFG/TFG/var/host_audit/latest/tfg_ubuntu_workstation_summary.txt
~/TFG/TFG/var/host_audit/latest/tfg_ubuntu_workstation_summary.json
```

Doctor unificado:

```text
~/TFG/TFG/var/host_audit/latest/doctor_bootstrap_ready_summary.txt
~/TFG/TFG/var/host_audit/latest/doctor_bootstrap_ready_summary.json
~/TFG/TFG/var/diagnostics/bundles/latest.zip
```

Grabaciones `rosbag2`:

```text
~/TFG/TFG/var/rosbags/
```

## Nota sobre `PRIVADO/`

En `LOCALTFG`, `PRIVADO/` forma parte del repositorio privado y el cold-start comun ejecuta esa extension despues del bootstrap comun. Esa fase no forma parte del contrato publico de `TFG`.

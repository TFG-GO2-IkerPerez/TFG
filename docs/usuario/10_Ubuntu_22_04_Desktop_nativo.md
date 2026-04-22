# Ubuntu 22.04 Desktop nativo

## Alcance

Esta guia es solo para una **Ubuntu 22.04 nueva** que aun no tiene el stack del proyecto.

Si vas a trabajar en **Windows + WSL2 + Docker Desktop**, usa la guia separada:

- [11_Windows_WSL2_ROS_GUI.md](11_Windows_WSL2_ROS_GUI.md)

## Regla de host

- la administracion diaria del host se puede hacer por SSH;
- la GUI oficial del proyecto (`rviz2`, `gazebo`, `gz sim`) se usa **localmente en Ubuntu**, no por SSH;
- el cold-flow solo prepara el host y clona los repos;
- el uso diario del stack se hace despues desde el repo clonado.

## Fase 1. Cold SSH

### Preparar los dos lanzadores en Windows

```powershell
cd C:\TFG\LOCAL\LOCALTFG
Copy-Item .\scripts\usb\tfg-cold-ssh.sh $env:USERPROFILE\Desktop\tfg-cold-ssh.sh
Copy-Item .\scripts\usb\tfg-cold-start-v2.sh $env:USERPROFILE\Desktop\tfg-cold-start-v2.sh
```

### Ejecutar `tfg-cold-ssh.sh` en la Ubuntu nueva

Con el pendrive conectado:

```bash
bash /media/$USER/<nombre-del-pendrive>/tfg-cold-ssh.sh
```

Ese script deja solo la capa minima de acceso:

- `openssh-server`
- `ufw`
- clave publica SSH si la pegas
- `PasswordAuthentication yes` temporal
- `PermitRootLogin no`
- `AllowUsers <tu_usuario>`
- resumen con IP LAN y fingerprint SSH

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

### Subir y lanzar `tfg-cold-start-v2.sh`

Desde Windows:

```powershell
scp $env:USERPROFILE\Desktop\tfg-cold-start-v2.sh <usuario_ubuntu>@<ip-lan>:~/tfg-cold-start-v2.sh
ssh <usuario_ubuntu>@<ip-lan>
```

Ya dentro de Ubuntu:

```bash
bash ~/tfg-cold-start-v2.sh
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
./scripts/update_host_repos.sh
./scripts/doctor_bootstrap_ready.sh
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

## Que hace `tfg-cold-start-v2.sh`

Ese lanzador no reconfigura SSH. La capa SSH queda separada en `tfg-cold-ssh.sh`.

El v2:

- instala la base APT comun del host;
- instala GitHub CLI;
- instala Docker Engine y plugins;
- ejecuta `gh auth login`;
- configura identidad Git global;
- clona o actualiza `LOCALTFG` en `~/TFG/LOCAL/LOCALTFG`;
- clona o actualiza `TFG` en `~/TFG/TFG`;
- ejecuta el bootstrap comun desde el repo clonado;
- en el repo privado `LOCALTFG`, lanza despues la extension `PRIVADO/`.

No debe absorber logica pesada de simulacion, DDS, `rosbag`, `nav2`, `MoveIt` o laboratorio.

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
~/.local/state/tfg-cold-start/logs/
~/.local/state/tfg-cold-start/latest/tfg_cold_start_summary.txt
~/.local/state/tfg-cold-start/latest/tfg_cold_start_summary.json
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

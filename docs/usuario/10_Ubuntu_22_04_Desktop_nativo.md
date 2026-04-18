# Ubuntu 22.04 Desktop nativo

## Alcance

Esta guia es solo para una **Ubuntu 22.04 nueva** que aun no tiene el stack del proyecto.

Si vas a trabajar en **Windows + WSL2 + Docker Desktop**, usa la guia separada:

- [11_Windows_WSL2_ROS_GUI.md](11_Windows_WSL2_ROS_GUI.md)

## Flujo canonico

La secuencia soportada queda reducida a cinco pasos:

1. ejecutar `tfg-cold-ssh.sh` localmente en la Ubuntu nueva;
2. entrar por SSH desde tu PC;
3. subir y lanzar `tfg-cold-start-v2.sh`;
4. completar `gh auth login` cuando se pida;
5. validar con `./scripts/doctor_bootstrap_ready.sh`.

## Preparar los dos lanzadores en Windows

Desde el repo:

```powershell
cd C:\TFG\LOCAL\LOCALTFG
Copy-Item .\scripts\usb\tfg-cold-ssh.sh $env:USERPROFILE\Desktop\tfg-cold-ssh.sh
Copy-Item .\scripts\usb\tfg-cold-start-v2.sh $env:USERPROFILE\Desktop\tfg-cold-start-v2.sh
```

## Paso 1. Ejecutar `tfg-cold-ssh.sh` en la Ubuntu nueva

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

## Paso 2. Entrar por SSH desde Windows

```powershell
ssh <usuario_ubuntu>@<ip-lan>
```

Si Windows avisa que la identidad del host ha cambiado:

```powershell
ssh-keygen -R <ip-del-host>
ssh <usuario_ubuntu>@<ip-del-host>
```

## Paso 3. Subir y lanzar `tfg-cold-start-v2.sh`

Desde Windows:

```powershell
scp $env:USERPROFILE\Desktop\tfg-cold-start-v2.sh <usuario_ubuntu>@<ip-lan>:~/tfg-cold-start-v2.sh
ssh <usuario_ubuntu>@<ip-lan>
```

Ya dentro de Ubuntu:

```bash
bash ~/tfg-cold-start-v2.sh
```

## Paso 4. Completar `gh auth login`

Cuando el script llegue al login:

- introduce tu `login` de GitHub si quieres validarlo;
- pega tu PAT en entrada oculta;
- usa preferentemente un token clasico con `repo`, `read:org` y `gist`;
- si tambien vas a consumir GHCR, anade `read:packages`;
- pulsa Enter cuando el script pida confirmacion.

## Paso 5. Validar con un solo comando

Dentro de Ubuntu:

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

Si quieres anadir tambien la validacion mock completa:

```bash
./scripts/doctor_bootstrap_ready.sh --with-mock
```

Ese wrapper agrupa en una sola pasada:

- `doctor_ssh_access.sh`
- `doctor_ubuntu_host.sh`
- `doctor_ros_graphics.sh`
- `collect_ubuntu_audit_bundle.sh`
- `validate_mock_campaigns.sh` solo con `--with-mock`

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

## Nota sobre `PRIVADO/`

En `LOCALTFG`, `PRIVADO/` forma parte del repositorio privado y el cold-start comun ejecuta esa extension despues del bootstrap comun. Esa fase no forma parte del contrato publico de `TFG`.

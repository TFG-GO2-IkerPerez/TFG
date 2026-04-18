# Tutoriales de referencia

## Bootstrap canonico de maquina nueva

### Ubuntu 22.04 nativo

Prepara los dos lanzadores:

```powershell
Copy-Item C:\TFG\LOCAL\LOCALTFG\scripts\usb\tfg_cold_ssh.sh $env:USERPROFILE\Desktop\tfg_cold_ssh.sh
Copy-Item C:\TFG\LOCAL\LOCALTFG\scripts\usb\tfg_cold_start_v2.sh $env:USERPROFILE\Desktop\tfg_cold_start_v2.sh
```

En la Ubuntu nueva:

```bash
bash /media/$USER/<nombre-del-pendrive>/tfg_cold_ssh.sh
```

Despues, desde Windows:

```powershell
scp $env:USERPROFILE\Desktop\tfg_cold_start_v2.sh <usuario_ubuntu>@<ip-lan>:~/tfg_cold_start_v2.sh
ssh <usuario_ubuntu>@<ip-lan>
```

Dentro de Ubuntu:

```bash
bash ~/tfg_cold_start_v2.sh
```

El v2 instala la base comun del host, pide `gh auth login`, clona `LOCALTFG` y `TFG`, ejecuta el bootstrap comun y, si existe `PRIVADO/`, lanza despues la extension privada.

Validacion corta recomendada:

```bash
cd ~/TFG/TFG
./scripts/doctor_bootstrap_ready.sh
```

### Windows + WSL2

```powershell
cd C:\TFG\LOCAL\LOCALTFG
.\scripts\bootstrap_wsl_tfg.ps1 -Distro Ubuntu-22.04
```

Al terminar, dentro de WSL:

```bash
cd /mnt/c/TFG/LOCAL/LOCALTFG
./scripts/doctor_bootstrap_ready.sh
```

## Login GHCR correcto

### Windows o PowerShell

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

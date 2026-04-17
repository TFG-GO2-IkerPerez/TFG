# Acceso remoto SSH

## Objetivo

Dejar el host Ubuntu 22.04 accesible por SSH desde otro PC sin meter capas privadas adicionales.

## Camino recomendado

1. habilitar SSH minimo en la Ubuntu nueva;
2. clonar `TFG`;
3. ejecutar `./scripts/bootstrap_ubuntu_ssh.sh`;
4. probar acceso por clave desde el otro PC;
5. ejecutar `./scripts/bootstrap_ubuntu_ssh.sh --disable-password`.

## Pre-clone minimo

Nada mas arrancar la maquina nueva:

```bash
sudo apt-get update
sudo apt-get install -y openssh-server
sudo systemctl enable --now ssh
sudo ufw allow OpenSSH
hostname
hostname -I
```

## Endurecimiento post-clone

Con `TFG` ya clonado:

```bash
cd ~/TFG/TFG
git fetch origin
git checkout -B promote/dual-host-readiness origin/promote/dual-host-readiness
chmod +x ./scripts/*.sh
./scripts/bootstrap_ubuntu_ssh.sh
./scripts/doctor_ssh_access.sh
```

El script:

- instala o confirma `openssh-server`;
- deja `PubkeyAuthentication yes`;
- deja `PasswordAuthentication yes` temporal para bootstrap;
- fija `PermitRootLogin no`;
- fija `AllowUsers <usuario_actual>`;
- instala historial bash con timestamps y `history -a`;
- imprime hostname, IP y fingerprint del host.

Cuando ya hayas probado el acceso por clave:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_ssh.sh --disable-password
./scripts/doctor_ssh_access.sh
```

## Cliente Windows

Desde el PC Windows:

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_windows_ssh_client.ps1 -UserName <usuario_ubuntu> -PrimaryHost <hostname_o_ip_principal> -LanHost <ip_lan>
```

Si necesitas subir la clave publica por password en el primer arranque:

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_windows_ssh_client.ps1 -UserName <usuario_ubuntu> -PrimaryHost <hostname_o_ip_principal> -LanHost <ip_lan> -BootstrapWithPassword
```

## Alias minimos

Los aliases minimos son:

- `tfg-ubuntu`
- `tfg-ubuntu-lan`

Prueba basica:

```powershell
ssh tfg-ubuntu
```

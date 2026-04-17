# Acceso remoto SSH

## Objetivo

Dejar el host Ubuntu 22.04 accesible por SSH desde otro PC sin meter dependencias adicionales ni servicios ajenos al contrato publico del repositorio.

## 1. Habilitacion minima pre-clone en Ubuntu

Nada mas arrancar la maquina nueva:

```bash
sudo apt-get update
sudo apt-get install -y openssh-server
sudo systemctl enable --now ssh
sudo ufw allow OpenSSH
hostname
hostname -I
```

Con eso ya puedes entrar por terminal remota y continuar la instalacion del repo.

## 2. Endurecimiento SSH post-clone

Con `TFG` ya clonado:

```bash
cd ~/TFG/TFG
git fetch origin
git checkout -B promote/dual-host-readiness origin/promote/dual-host-readiness
chmod +x ./scripts/*.sh
./scripts/bootstrap_ubuntu_ssh.sh
./scripts/doctor_ssh_access.sh
```

El bootstrap:

- instala o confirma `openssh-server`;
- activa `ssh`;
- crea una configuracion gestionada con `PubkeyAuthentication yes`;
- deja `PasswordAuthentication yes` para el bootstrap inicial;
- fija `PermitRootLogin no`;
- fija `AllowUsers <usuario_actual>`;
- activa `ufw` con `deny incoming` y `22/tcp`;
- habilita historial bash con timestamps y `history -a`.

Cuando ya hayas probado el acceso por clave desde el otro PC:

```bash
cd ~/TFG/TFG
./scripts/bootstrap_ubuntu_ssh.sh --disable-password
./scripts/doctor_ssh_access.sh
```

## 3. Cliente Windows

Desde el PC Windows:

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_windows_ssh_client.ps1 -UserName <usuario_ubuntu> -PrimaryHost <hostname_o_ip_principal> -LanHost <ip_lan>
```

Si necesitas dar de alta la clave publica por password en el primer bootstrap:

```powershell
cd C:\TFG\TFG
.\scripts\bootstrap_windows_ssh_client.ps1 -UserName <usuario_ubuntu> -PrimaryHost <hostname_o_ip_principal> -LanHost <ip_lan> -BootstrapWithPassword
```

## 4. Aliases minimos

Referencia: [env/ssh/ssh_config.tfg-ubuntu.example](../../env/ssh/ssh_config.tfg-ubuntu.example)

Los aliases minimos son:

- `tfg-ubuntu`
- `tfg-ubuntu-lan`

Prueba basica:

```powershell
ssh tfg-ubuntu
```

## 5. Uso recomendado

- terminal remota directa con `ssh tfg-ubuntu`;
- cliente Remote-SSH generico apuntando al alias `tfg-ubuntu`;
- validacion del host con `./scripts/doctor_ssh_access.sh`.

No se documentan aqui capas privadas adicionales. Este repositorio mantiene solo la ruta neutra de operacion remota por SSH.

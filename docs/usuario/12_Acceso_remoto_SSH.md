# Acceso remoto SSH

## Objetivo

Dejar una Ubuntu 22.04 nueva accesible por SSH desde otro PC con una capa publica, minima y neutra.

Esta guia cubre SSH y la capa VPN opcional. El flujo completo de maquina nueva vive en:

- [10_Ubuntu_22_04_Desktop_nativo.md](10_Ubuntu_22_04_Desktop_nativo.md)
- [16_Base_fria_migracion.md](16_Base_fria_migracion.md)

## Flujo recomendado

1. ejecutar `base fria/00-preparar-acceso.sh` localmente en la Ubuntu nueva;
2. anotar la IP LAN y el fingerprint;
3. si hay auth key, dejar Tailscale autenticado; si no, saltarlo con Enter;
4. entrar por SSH desde Windows;
5. si el objetivo es dejar la maquina completa, seguir con `base fria/01-instalar-stack-tfg.sh`;
6. desactivar password solo cuando la clave publica ya funcione.

## Script soportado

Desde el repo:

```powershell
cd C:\TFG\TFG
.\scripts\export_base_fria.ps1
```

En la Ubuntu nueva:

```bash
bash "/media/$USER/<nombre-del-pendrive>/base fria/00-preparar-acceso.sh"
```

Ese lanzador deja:

- `openssh-server` instalado y habilitado;
- `ufw` con `OpenSSH` abierto;
- `PermitRootLogin no`;
- `AllowUsers <usuario>`;
- `PasswordAuthentication yes` temporal;
- clave publica instalada si la pegas durante el arranque.
- Tailscale instalado y opcionalmente autenticado.

## Tailscale

Variables:

```bash
export TAILSCALE_AUTHKEY='<auth-key-efimera>'
export TFG_TAILSCALE_ACCEPT_DNS=false
```

Sin auth key, el script pregunta:

- Enter: saltar y continuar;
- `login`: abrir login interactivo con timeout.

La cuenta no se hardcodea. Depende del login o de la auth key usada.

## Conexion desde Windows

```powershell
ssh <usuario_ubuntu>@<ip-lan>
```

Si Windows muestra que la huella del host ha cambiado:

```powershell
ssh-keygen -R <ip-del-host>
ssh <usuario_ubuntu>@<ip-del-host>
```

## Elegir la IP correcta

Cuando Ubuntu imprime varias IP con `hostname -I`:

- usa la IP LAN de tu red, normalmente `192.168.x.x`;
- ignora `172.17.0.1` si corresponde a Docker;
- si dudas, compruebalo en Ubuntu con `ip -br addr`.

Comprobacion rapida desde Windows:

```powershell
Test-Connection <ip-lan> -Count 1
```

## Clave publica SSH

En Windows:

```powershell
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub
```

Si no existe:

```powershell
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\id_ed25519 -N ""
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub
```

Pega esa linea completa cuando `00-preparar-acceso.sh` la pida.

## Cierre correcto

La capa SSH se considera lista cuando:

- puedes entrar por `ssh <usuario>@<ip>`;
- el host responde por clave o, como minimo, por password temporal de rescate;
- root sigue bloqueado;
- password se desactiva solo despues de comprobar acceso por clave.

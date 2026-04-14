# 03. HTTPS en movil

## Objetivo

Dejar el acceso web del movil preparado para usar microfono real sobre la UI del TFG.

## Cuando aplica

- si vas a usar el movil como interfaz principal
- si quieres `push-to-talk`
- si la UI se va a abrir desde otro dispositivo de la LAN

## Por que es obligatorio

El navegador del movil no dara acceso al microfono si la pagina no se sirve en un contexto seguro. Para esta PoC, eso significa `https://`.

## Estado actual ya preparado por mi

- el gateway HTTPS ya puede arrancarse en WSL2
- los certificados se guardan en `~/TFG/certs/mobile_local`
- existe un generador Linux: `scripts/generate_https_certs_wsl.sh`
- existe un generador Windows con SAN para IPs reales: `scripts/generate_https_certs_wsl.ps1`
- existe un script de arranque HTTPS con ROS: `scripts/run_voice_stack_ros_wsl.sh`
- existe un script de publicacion por Tailscale: `scripts/publish_tailscale_gateway.ps1`
- existe un script de publicacion por LAN: `scripts/publish_wsl_https_gateway.ps1`
- la UI ya se ha validado abriendo desde el movil por Tailscale

## Flujo recomendado completo

### Camino preferido. Tailscale

Usa este camino si tu movil y tu PC ya estan conectados a Tailscale. Es el camino mas fiable en redes como `eduroam`.

#### Paso 1. Arrancar el stack HTTPS en Ubuntu

```bash
cd /mnt/c/TFG
./scripts/setup_wsl_home_layout.sh
cd ~/TFG/repo
./scripts/run_voice_stack_ros_wsl.sh
```

#### Paso 2. Publicar el gateway por Tailscale en Windows

```powershell
.\scripts\publish_tailscale_gateway.ps1
```

Ahora la URL buena pasa a ser:

```text
https://<tu-dns-de-tailscale>/
```

En tu caso actual, el script esta devolviendo:

```text
https://iker.tail36b7c1.ts.net/
```

#### Paso 3. Abrir la URL en el movil

1. Verifica que Tailscale esta activo en el movil.
2. Abre la URL que te haya impreso `publish_tailscale_gateway.ps1`.
3. Acepta el permiso de microfono cuando el navegador lo pida.
4. Usa primero `Estado` y `STOP` desde el dock inferior.
5. Abre `Rapido`, elige la categoria adecuada y lanza acciones preescritas antes de probar voz.

#### Ventajas de este camino

- no dependes de la LAN local
- evita problemas de aislamiento de clientes en `eduroam`
- usas un dominio HTTPS valido de Tailscale
- deja de ser necesario pelear con la IP de Windows para el movil

### Camino alternativo. LAN local con portproxy

Usalo solo si no quieres depender de Tailscale.

### Paso 1. Regenerar certificado con IPs reales de Windows

Ejecuta en Windows PowerShell:

```powershell
.\scripts\generate_https_certs_wsl.ps1
```

Esto genera un certificado nuevo dentro de WSL con:

- `localhost`
- `tfg-local`
- el nombre del PC Windows
- las IPv4 utiles detectadas en Windows

### Paso 2. Sincronizar la copia nativa de WSL

Ejecuta en Ubuntu:

```bash
cd /mnt/c/TFG
./scripts/setup_wsl_home_layout.sh
```

### Paso 3. Arrancar el stack HTTPS con ROS

Ejecuta en Ubuntu:

```bash
cd ~/TFG/repo
./scripts/run_voice_stack_ros_wsl.sh
```

Si quieres usar Vosk como backend ASR ligero:

```bash
cd ~/TFG/repo
./scripts/run_voice_stack_vosk_wsl.sh
```

### Paso 4. Publicar el puerto 8443 a la LAN

Ejecuta en Windows PowerShell **como administrador**:

```powershell
.\scripts\publish_wsl_https_gateway.ps1
```

Este paso crea:

- `portproxy` de Windows hacia WSL2
- regla de firewall para `8443/TCP`

### Paso 5. Abrir la URL desde el movil

Usa en el movil:

```text
https://IP_DE_TU_PC_WINDOWS:8443
```

No uses la IP interna de WSL2 desde el movil. Para la LAN debes usar la IP del PC Windows.

### Paso 6. Aceptar el certificado y permitir el microfono

1. Abre la URL HTTPS.
2. Si el navegador avisa de certificado no privado, entra en opciones avanzadas.
3. Continua bajo tu propia decision en el dispositivo.
4. Cuando la web cargue, acepta el permiso de microfono.
5. Haz una prueba de captura con `push-to-talk`.

## Validacion esperada

- `https://localhost:8443/api/health` funciona en Windows
- la URL `https://<tu-dns-de-tailscale>/` carga en el movil si usas Tailscale
- `https://IP_DE_TU_PC_WINDOWS:8443` carga en el movil si usas LAN
- el navegador deja solicitar microfono
- la UI web queda util para PoC

## Si no funciona

Revisa en este orden:

1. El stack sigue levantado en Ubuntu.
2. Si usas Tailscale, confirma que ambos dispositivos siguen conectados.
3. Si usas LAN, confirma que el puerto `8443` esta publicado con PowerShell administrador.
4. Si usas LAN, confirma que el movil y el PC estan en la misma red.
5. Si usas LAN, confirma que la IP usada es la del PC Windows y no la de WSL.
6. Si usas LAN, regenera el certificado si ha cambiado la red o la IP.

## Bloqueos

- aceptar el permiso de microfono en el movil es una accion manual tuya
- la via LAN sigue requiriendo `portproxy` y firewall, pero ya no es obligatoria si usas Tailscale

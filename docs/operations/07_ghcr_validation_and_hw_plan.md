# GHCR validation and Ubuntu HW plan

## Objetivo

Separar dos caminos operativos:

- validación de consumo de imágenes publicadas en GHCR
- ejecución real del perfil `hw` en Ubuntu 22.04 nativo

## Validación GHCR

Uso:

```bash
./scripts/validate_ghcr_release.sh
```

Ruta equivalente en Windows:

```powershell
.\scripts\validate_ghcr_release.ps1
```

Lo que hace:

0. si se desea una validación fría, ejecutar antes `cold_reset_tfg_docker`
1. descarga `robot-base`, `robot-unitree`, `robot-app-dev` y `robot-release` desde GHCR cuando el tag es `stable` o `vX.Y.Z`
2. si el tag es interno, descarga `robot-base-internal`, `robot-unitree-internal`, `robot-app-dev-internal` y `robot-release-internal`
3. exporta `TFG_RELEASE_IMAGE`
4. levanta `voice-gateway-release` con el perfil `release`
5. ejecuta el smoke del endpoint `/api/health`
6. desmonta el stack al terminar

Si GHCR responde `unauthorized`, la validación queda bloqueada por visibilidad privada del paquete o por falta de autenticación local con `read:packages`.

## Plan Ubuntu 22.04 nativo

### Fase 1. Preparación del host

- instalar `Docker Engine` y `docker compose`
- confirmar `docker info`
- copiar `.env.example` a `.env` solo si hace falta personalizar `ROS_DOMAIN_ID` o transcriber
- verificar que el host está en la misma red del robot

### Fase 2. Validación previa sin robot

Si se quiere una validación totalmente fría del proyecto:

```bash
./scripts/cold_reset_tfg_docker.sh
```

```bash
./scripts/validate_ghcr_release.sh
```

El objetivo es comprobar:

- pull correcto desde GHCR
- arranque correcto del `robot-release`
- smoke HTTP correcto sin build local

### Fase 3. Arranque `hw` desde imagen publicada

```bash
./scripts/run_hw_release.sh
```

Esto usa:

- perfil `hw-release`
- `network_mode: host`
- imagen `robot-release` ya publicada

### Fase 4. Validación real

Registrar en `docs/status/CURRENT_STATUS.md`:

- fecha de prueba
- host usado
- `ROS_DOMAIN_ID`
- red usada
- resultado de descubrimiento DDS
- resultado del gateway
- incidencias y latencia observada

## Variables útiles

- `TFG_GHCR_NAMESPACE`
- `TFG_RELEASE_TAG`
- `TFG_RELEASE_IMAGE`
- `ROS_DOMAIN_ID`
- `VOICE_GATEWAY_TRANSCRIBER`

## Criterio de aceptación

Se considera consumido correctamente desde GHCR cuando:

- la imagen `robot-release:stable` se descarga sin build local
- `voice-gateway-release` responde `status=ok`
- `hw-release` arranca en Ubuntu 22.04 nativo

El perfil `hw` solo queda homologado cuando se pruebe con `Go2W + D1` reales.

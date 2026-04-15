# GHCR validation and Ubuntu HW plan

## Objetivo

Separar dos caminos operativos:

- validacion de consumo de imagenes publicadas en GHCR
- ejecucion real del perfil `hw` en Ubuntu 22.04 nativo

## Validacion GHCR

Uso:

```bash
./scripts/validate_ghcr_release.sh
```

Ruta equivalente en Windows:

```powershell
.\scripts\validate_ghcr_release.ps1
```

Lo que hace:

0. si se desea una validacion fria, ejecutar antes `cold_reset_tfg_docker`
1. descarga `robot-base`, `robot-unitree`, `robot-app-dev` y `robot-release` desde GHCR
2. exporta `TFG_RELEASE_IMAGE`
3. levanta `voice-gateway-release` con el perfil `release`
4. ejecuta el smoke del endpoint `/api/health`
5. desmonta el stack al terminar

Si GHCR responde `unauthorized`, la validacion queda bloqueada por visibilidad privada del paquete o por falta de autenticacion local con `read:packages`.

## Plan Ubuntu 22.04 nativo

### Fase 1. Preparacion del host

- instalar `Docker Engine` y `docker compose`
- confirmar `docker info`
- copiar `.env.example` a `.env` solo si hace falta personalizar `ROS_DOMAIN_ID` o transcriber
- verificar que el host esta en la misma red del robot

### Fase 2. Validacion previa sin robot

Si se quiere una validacion totalmente fria del proyecto:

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

### Fase 4. Validacion real

Registrar en `docs/status/CURRENT_STATUS.md`:

- fecha de prueba
- host usado
- `ROS_DOMAIN_ID`
- red usada
- resultado de descubrimiento DDS
- resultado del gateway
- incidencias y latencia observada

## Variables utiles

- `TFG_GHCR_NAMESPACE`
- `TFG_RELEASE_TAG`
- `TFG_RELEASE_IMAGE`
- `ROS_DOMAIN_ID`
- `VOICE_GATEWAY_TRANSCRIBER`

## Criterio de aceptacion

Se considera consumido correctamente desde GHCR cuando:

- la imagen `robot-release:stable` se descarga sin build local
- `voice-gateway-release` responde `status=ok`
- `hw-release` arranca en Ubuntu 22.04 nativo

El perfil `hw` solo queda homologado cuando se pruebe con `Go2W + D1` reales.

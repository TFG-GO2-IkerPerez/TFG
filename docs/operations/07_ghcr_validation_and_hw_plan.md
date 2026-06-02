# GHCR validation and Ubuntu HW plan

## Objetivo

Separar dos caminos operativos:

- validación de consumo de imágenes publicadas en GHCR,
- ejecución real del perfil `hw` en Ubuntu 22.04 nativo.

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

1. hace pre-clean del proyecto `tfg-go2` para evitar conflictos de puertos o residuos de perfiles anteriores,
2. descarga `robot-base`, `robot-unitree`, `robot-app-dev` y `robot-release` desde GHCR,
3. exporta `TFG_RELEASE_IMAGE`,
4. levanta `voice-gateway-release` con el perfil `release`,
5. ejecuta el smoke del endpoint `/api/health`,
6. ejecuta el runner de escenarios mock contractuales,
7. desmonta el stack al terminar.

## Plan Ubuntu 22.04 nativo

### Fase 1. Preparación del host

- instalar `Docker Engine` y `docker compose`,
- confirmar `docker info`,
- copiar `.env.example` a `.env` solo si hace falta personalizar `ROS_DOMAIN_ID` o transcriber,
- verificar que el host está en la misma red del robot.

### Fase 2. Validación previa sin robot

```bash
./scripts/validate_ghcr_release.sh
```

El objetivo es comprobar:

- pull correcto desde GHCR,
- arranque correcto del `robot-release`,
- smoke HTTP correcto sin build local,
- ejecución correcta del contrato mock mínimo sin rehacer build local.

### Fase 2.5. Preflight de red DDS

Antes de arrancar `hw-release`, el host Ubuntu debe demostrar descubrimiento DDS funcional.

Orden oficial:

1. comprobar `ROS_DOMAIN_ID` y `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`,
2. revisar interfaz activa y ruta por defecto con `ip -brief addr` e `ip route`,
3. ejecutar `ros2 multicast receive` y `ros2 multicast send`,
4. solo si falla, revisar `sudo ufw status`,
5. si UFW está activo y el test falla, abrir multicast UDP a `224.0.0.0/4` y recargar,
6. si sigue fallando o es intermitente, fijar interfaz con `tools/network/render_cyclonedds_config.py`.

La plantilla XML y el generador se usan para renderizar el archivo del host y exportar `CYCLONEDDS_URI`.

### Fase 3. Arranque `hw` desde imagen publicada

```bash
./scripts/run_hw_release.sh
```

Esto usa:

- perfil `hw-release`,
- `network_mode: host`,
- imagen `robot-release` ya publicada.

### Fase 4. Validación real

Registrar en `docs/status/CURRENT_STATUS.md`:

- fecha de prueba,
- host usado,
- `ROS_DOMAIN_ID`,
- red usada,
- estado de UFW,
- interfaz efectiva usada por CycloneDDS,
- resultado de descubrimiento DDS,
- resultado del gateway,
- incidencias y latencia observada.

## Variables útiles

- `TFG_GHCR_NAMESPACE`
- `TFG_RELEASE_TAG`
- `TFG_RELEASE_IMAGE`
- `ROS_DOMAIN_ID`
- `VOICE_GATEWAY_TRANSCRIBER`
- `CYCLONEDDS_URI`

## Criterio de aceptación

Se considera consumido correctamente desde GHCR cuando:

- la imagen `robot-release:stable` se descarga sin build local,
- `voice-gateway-release` responde `status=ok`,
- los escenarios mock contractuales mínimos pasan,
- el teardown no deja contenedores `tfg-go2` vivos al terminar,
- `hw-release` arranca en Ubuntu 22.04 nativo,
- existe evidencia de descubrimiento DDS funcional.

El perfil `hw` solo queda homologado cuando se pruebe con `Go2W + D1` reales.

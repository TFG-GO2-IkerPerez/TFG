# Layout nativo de Ubuntu WSL

## Objetivo

Separar el trabajo Linux del montaje Windows y dejar todo lo usado en Ubuntu dentro de `~/TFG`.

## Cuando aplica

- cuando uses WSL2 como entorno principal
- cuando prepares certificados, logs, modelos o builds ROS
- cuando quieras tener todo ordenado igual que en Windows

## Estructura actual

- `~/TFG/repo`: copia nativa Linux del repositorio
- `~/TFG/windows_repo`: enlace a `C:\TFG`
- `~/TFG/certs`: certificados HTTPS
- `~/TFG/downloads/unitree`: repos y descargas Unitree
- `~/TFG/downloads/models`: modelos ASR
- `~/TFG/logs`: logs de servicios
- `~/TFG/runtime`: PID files y estado temporal
- `~/TFG/cache`: caches auxiliares
- `~/TFG/exports`: salidas preparadas
- `~/TFG/tmp`: temporales

## Paso de resincronizacion

```bash
cd /mnt/c/TFG
./scripts/setup_wsl_home_layout.sh
```

## Validacion esperada

- existe `~/TFG`
- existe `~/TFG/repo`
- existe `~/TFG/windows_repo`
- todo lo Linux queda organizado fuera del repo

## Bloqueos

- cuando cambias el repo en Windows debes resincronizar `~/TFG/repo`

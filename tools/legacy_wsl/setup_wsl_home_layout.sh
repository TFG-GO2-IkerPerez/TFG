#!/usr/bin/env bash
set -euo pipefail

windows_repo="/mnt/c/TFG"
wsl_root="${HOME}/TFG"
wsl_repo="${wsl_root}/repo"

mkdir -p \
  "${wsl_root}/cache" \
  "${wsl_root}/certs" \
  "${wsl_root}/downloads" \
  "${wsl_root}/downloads/models" \
  "${wsl_root}/downloads/unitree" \
  "${wsl_root}/exports" \
  "${wsl_root}/logs" \
  "${wsl_root}/runtime" \
  "${wsl_root}/tmp"

ln -sfn "$windows_repo" "${wsl_root}/windows_repo"

rsync -a --delete \
  --exclude ".git/" \
  --exclude ".venv/" \
  --exclude ".history/" \
  --exclude ".pytest_cache/" \
  --exclude "__pycache__/" \
  --exclude "tfg_ws/build/" \
  --exclude "tfg_ws/install/" \
  --exclude "tfg_ws/log/" \
  --exclude "var/wheels/" \
  --exclude "var/bootstrap/" \
  "$windows_repo/" "$wsl_repo/"

cat > "${wsl_root}/README.md" <<'EOF'
# TFG en Ubuntu WSL

## Carpetas

- `repo/`: copia de trabajo nativa del repositorio para Linux
- `windows_repo/`: enlace al repositorio original en `C:\TFG`
- `certs/`: certificados HTTPS locales para pruebas con movil
- `downloads/`: descargas auxiliares y artefactos externos
- `downloads/unitree/`: repos oficiales y material descargado de Unitree
- `downloads/models/`: modelos ASR y otros artefactos grandes
- `cache/`: caches Linux/ROS si se quieren aislar del repo
- `logs/`: logs de ejecucion de servicios y pruebas
- `runtime/`: PID files y estado temporal de servicios
- `exports/`: salidas listas para copiar o mover
- `tmp/`: ficheros temporales de trabajo

## Flujo recomendado

1. Trabajar en `~/TFG/repo` para todo lo que sea Linux/ROS.
2. Usar `~/TFG/windows_repo` solo como referencia o intercambio.
3. Sincronizar de nuevo ejecutando `setup_wsl_home_layout.sh` cuando quieras refrescar la copia nativa.
EOF

echo "Estructura WSL lista en ${wsl_root}"
echo "Repo nativo sincronizado en ${wsl_repo}"

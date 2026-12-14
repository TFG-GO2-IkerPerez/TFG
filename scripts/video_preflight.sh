#!/usr/bin/env bash
# ==============================================================================
# Script de Preflight para Sesión de Grabación - Video TFG Go2-D1
# ==============================================================================
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

require_live_yolo=0
require_obs_live=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --require-live-yolo)
            require_live_yolo=1
            shift
            ;;
        --require-obs-live)
            require_obs_live=1
            shift
            ;;
        -h|--help)
            cat <<'EOF'
Uso: ./scripts/video_preflight.sh [--require-live-yolo] [--require-obs-live]

Sin opciones valida host, captura y artefactos YOLO locales.
--require-live-yolo exige una simulacion activa, una deteccion real y la
correlacion RGB -> inventario -> health -> imagen anotada.
--require-obs-live exige OBS activo, sus 15 escenas, 1440p60, NVENC y las
tres pistas de audio de produccion.
EOF
            exit 0
            ;;
        *)
            echo "Opcion desconocida: $1" >&2
            exit 2
            ;;
    esac
done

BOLD='\033[1m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${BOLD}====================================================${NC}"
echo -e "${BOLD}   PREFLIGHT CHECKLIST - VIDEO TFG GO2-D1          ${NC}"
echo -e "${BOLD}====================================================${NC}"
echo "Fecha: $(date)"
echo ""

ERRORS=0
WARNINGS=0

check_pass() {
    echo -e "  [${GREEN}PASS${NC}] $1"
}

check_warn() {
    echo -e "  [${YELLOW}WARN${NC}] $1"
    WARNINGS=$((WARNINGS + 1))
}

check_fail() {
    echo -e "  [${RED}FAIL${NC}] $1"
    ERRORS=$((ERRORS + 1))
}

# 1. GPU & Driver NVIDIA
echo -e "${BOLD}1. Verificando GPU y Drivers NVIDIA...${NC}"
if command -v nvidia-smi &> /dev/null; then
    DRIVER_VER=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -n 1)
    GPU_NAME=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -n 1)
    VRAM_FREE=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -n 1)
    check_pass "GPU: $GPU_NAME (Driver $DRIVER_VER)"
    if [ "$VRAM_FREE" -gt 3000 ]; then
        check_pass "VRAM libre aceptable: ${VRAM_FREE} MB"
    else
        check_warn "VRAM libre ajustada: ${VRAM_FREE} MB"
    fi
else
    check_fail "nvidia-smi no está disponible"
fi

# 2. Espacio en Disco
echo ""
echo -e "${BOLD}2. Verificando espacio en disco...${NC}"
FREE_DISK_GB=$(df -BG /home/tfgold | awk 'NR==2 {print $4}' | sed 's/G//')
if [ "$FREE_DISK_GB" -ge 35 ]; then
    check_pass "Espacio libre en disco suficiente: ${FREE_DISK_GB} GB (Requerido >= 35 GB)"
else
    check_warn "Espacio en disco bajo: ${FREE_DISK_GB} GB libre"
fi

# 3. Audio PulseAudio / PipeWire
echo ""
echo -e "${BOLD}3. Verificando sistema de audio...${NC}"
if command -v pactl &> /dev/null; then
    if pactl info &> /dev/null; then
        check_pass "Servidor de audio PulseAudio/PipeWire activo"
    else
        check_fail "Servidor de audio no responde"
    fi
else
    check_warn "pactl no instalado, no se pudo verificar audio"
fi

# 4. Ollama & Modelo Local
echo ""
echo -e "${BOLD}4. Verificando servidor Ollama...${NC}"
if curl -s http://127.0.0.1:11434/api/tags &> /dev/null; then
    check_pass "Ollama respondiendo en http://127.0.0.1:11434"
else
    check_warn "Ollama no detectado en el puerto 11434 (el modelo local responderá por fallback/reglas)"
fi

# 5. Centro de Control TFG
echo ""
echo -e "${BOLD}5. Verificando Centro de Control TFG...${NC}"
if curl -s http://127.0.0.1:8010/control &> /dev/null; then
    check_pass "Centro de Control activo en http://127.0.0.1:8010/control"
else
    check_warn "Centro de Control no activo aún en puerto 8010 (recuerda iniciarlo antes de grabar)"
fi

# 6. Captura y escenas de OBS Studio
echo ""
echo -e "${BOLD}6. Verificando configuración de OBS Studio...${NC}"
OBS_CONFIG="$HOME/.config/obs-studio/basic/scenes/Plan_Maestro_TFG.json"
OBS_PROFILE="$HOME/.config/obs-studio/basic/profiles/TFG_Production/basic.ini"
OBS_ENCODER="$HOME/.config/obs-studio/basic/profiles/TFG_Production/recordEncoder.json"
if command -v obs &> /dev/null; then
    check_pass "OBS disponible: $(obs --version 2>/dev/null | head -n 1)"
else
    check_fail "OBS Studio no esta instalado"
fi
if [ -s "$OBS_CONFIG" ]; then
    check_pass "Colección de escenas Plan_Maestro_TFG.json presente en OBS"
else
    check_fail "No se encontró $OBS_CONFIG"
fi
set +e
OBS_PROFILE_SUMMARY="$(
    /usr/bin/python3 - "$OBS_PROFILE" "$OBS_ENCODER" <<'PY'
import configparser
import json
from pathlib import Path
import sys

profile_path = Path(sys.argv[1])
encoder_path = Path(sys.argv[2])
parser = configparser.ConfigParser(interpolation=None)
parser.optionxform = str
if not profile_path.is_file() or not encoder_path.is_file():
    raise SystemExit("perfil o encoder ausente")
parser.read(profile_path, encoding="utf-8")
encoder = json.loads(encoder_path.read_text(encoding="utf-8"))
checks = {
    "advanced": parser.get("Output", "Mode", fallback="") == "Advanced",
    "mkv": parser.get("AdvOut", "RecFormat2", fallback="") == "mkv",
    "tracks": parser.get("AdvOut", "RecTracks", fallback="") == "7",
    "nvenc": parser.get("AdvOut", "RecEncoder", fallback="") == "ffmpeg_nvenc",
    "canvas": (
        parser.get("Video", "OutputCX", fallback="") == "2560"
        and parser.get("Video", "OutputCY", fallback="") == "1440"
        and parser.get("Video", "FPSCommon", fallback="") == "60"
    ),
    "cqp": (
        encoder.get("rate_control") == "CQP"
        and encoder.get("cqp") == 20
        and encoder.get("preset") == "p5"
        and encoder.get("keyint_sec") == 2
    ),
}
failed = [name for name, passed in checks.items() if not passed]
if failed:
    raise SystemExit("fallos=" + ",".join(failed))
print("1440p60, MKV, NVENC CQP20/P5, pistas 1+2+3")
PY
)"
obs_profile_rc=$?
set -e
if [[ $obs_profile_rc -eq 0 ]]; then
    check_pass "Perfil TFG_Production: $OBS_PROFILE_SUMMARY"
else
    check_fail "Perfil OBS de produccion invalido: $OBS_PROFILE_SUMMARY"
fi
if pgrep -x obs >/dev/null 2>&1; then
    set +e
    OBS_LIVE_AUDIT="$(
        /usr/bin/python3 "$repo_root/tools/configure_obs_production.py" audit 2>&1
    )"
    obs_live_rc=$?
    set -e
    if [[ $obs_live_rc -eq 0 ]]; then
        check_pass "OBS vivo: 15 escenas, fuentes reales y audio enrutado"
    elif [[ $require_obs_live -eq 1 ]]; then
        check_fail "OBS vivo no supera su auditoria: $OBS_LIVE_AUDIT"
    else
        check_warn "OBS esta abierto pero su auditoria no pasa"
    fi
elif [[ $require_obs_live -eq 1 ]]; then
    check_fail "OBS no esta activo; ejecuta ./scripts/video_obs_prepare.sh"
else
    check_warn "OBS no esta activo; se validó únicamente su perfil local"
fi
if curl -fsS http://127.0.0.1:8765/health >/dev/null 2>&1; then
    check_pass "Visualizador ROS/metricas disponible en 127.0.0.1:8765"
elif [[ $require_obs_live -eq 1 ]]; then
    check_fail "Falta el visualizador; ejecuta ./scripts/video_visualizers.sh start"
else
    check_warn "Visualizador ROS/metricas no iniciado"
fi
FFMPEG_ENCODERS="$(ffmpeg -hide_banner -encoders 2>/dev/null || true)"
if grep -q 'h264_nvenc' <<<"$FFMPEG_ENCODERS"; then
    check_pass "FFmpeg/NVENC H.264 disponible"
else
    check_fail "No se detecto el codificador h264_nvenc"
fi

# 7. Perfiles de RViz
echo ""
echo -e "${BOLD}7. Verificando perfiles de RViz2...${NC}"
if [ -f "config/rviz/video_navigation.rviz" ] && [ -f "config/rviz/video_safety.rviz" ]; then
    check_pass "Perfiles video_navigation.rviz y video_safety.rviz listos"
else
    check_fail "Faltan perfiles de RViz en config/rviz/"
fi

# 8. Perfil YOLOE local y evidencia de calidad
echo ""
echo -e "${BOLD}8. Verificando observador YOLOE local...${NC}"
YOLO_WEIGHTS="$repo_root/.deps/perception/yoloe-26s-seg-lab-prompts.pt"
YOLO_REPORT="$repo_root/var/perception/yoloe_lab_profile/lab-quality-640.json"
if [[ ! -s "$YOLO_WEIGHTS" || ! -s "$YOLO_REPORT" ]]; then
    check_fail "Faltan pesos YOLOE preparados o su informe de calidad"
else
    set +e
    YOLO_SUMMARY="$(
        python3 - "$YOLO_WEIGHTS" "$YOLO_REPORT" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

weights = Path(sys.argv[1])
report_path = Path(sys.argv[2])
report = json.loads(report_path.read_text(encoding="utf-8"))
actual_hash = hashlib.sha256(weights.read_bytes()).hexdigest()
expected_hash = report["prepared_model"]["weights"]["sha256"]
quality = report["quality"]
checks = {
    "schema": report.get("schema") == "tfg.perception.yoloe-lab-profile-report.v1",
    "runtime_valid": report.get("runtime_valid") is True,
    "quality_accepted": report.get("quality_accepted") is True,
    "weights_hash": actual_hash == expected_hash,
    "observation_only": quality.get("authority") == "observation_only",
    "no_movement_authority": quality.get("movement_authority") == "none",
    "clean_reload": report.get("clean_process_reload", {}).get("ok") is True,
    "offline": report.get("offline", {}).get("network_blocked") is True,
}
failed = [name for name, passed in checks.items() if not passed]
if failed:
    raise SystemExit("fallos=" + ",".join(failed))
metrics = quality["metrics"]
print(
    "perfil aceptado; "
    f"recall={metrics['presence_recall']:.2f}; "
    f"cobertura={metrics['required_class_coverage']:.2f}; "
    f"sha256={actual_hash[:12]}..."
)
PY
    )"
    yolo_rc=$?
    set -e
    if [[ $yolo_rc -eq 0 ]]; then
        check_pass "YOLOE $YOLO_SUMMARY"
    else
        check_fail "El perfil YOLOE no supera su contrato local: $YOLO_SUMMARY"
    fi
fi

# 9. Evidencia YOLO viva, solo cuando la toma la requiere
echo ""
echo -e "${BOLD}9. Verificando observador YOLO vivo...${NC}"
if [[ $require_live_yolo -eq 1 ]]; then
    if [[ ! -e "$repo_root/var/voice_nav2_demo/latest" ]]; then
        check_fail "No existe una simulacion activa para validar YOLO"
    elif "$repo_root/scripts/validate_sim_yolo_observer.sh"; then
        check_pass "RGB orbital, deteccion, inventario, health e imagen anotada correlacionados"
    else
        check_fail "La validacion YOLO viva no alcanzo PASS"
    fi
else
    check_warn "Validacion YOLO viva pendiente; repetir con --require-live-yolo tras levantar la simulacion"
fi

echo ""
echo -e "${BOLD}====================================================${NC}"
if [ "$ERRORS" -eq 0 ]; then
    echo -e "${GREEN}${BOLD}PREFLIGHT COMPLETADO CON ÉXITO ($WARNINGS advertencias)${NC}"
    echo "¡Listo para iniciar la grabación!"
    exit 0
else
    echo -e "${RED}${BOLD}PREFLIGHT CON ERRORES ($ERRORS errores, $WARNINGS advertencias)${NC}"
    echo "Corrige los errores antes de empezar a grabar."
    exit 1
fi

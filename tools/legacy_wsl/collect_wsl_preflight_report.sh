#!/usr/bin/env bash
set -euo pipefail

wsl_root="${HOME}/TFG"
repo_root="${wsl_root}/repo"
exports_dir="${wsl_root}/exports"
report_path="${exports_dir}/wsl_preflight_report.md"

mkdir -p "$exports_dir"

ros_distro="${ROS_DISTRO:-}"
if [[ -z "$ros_distro" && -f /opt/ros/jazzy/setup.bash ]]; then
  set +u
  source /opt/ros/jazzy/setup.bash
  set -u
  ros_distro="${ROS_DISTRO:-}"
fi

ubuntu_version="$(. /etc/os-release && printf '%s %s' "$NAME" "$VERSION_ID")"
kernel_version="$(uname -r)"
hostname_value="$(hostname)"
ips_value="$(hostname -I 2>/dev/null || true)"
python_version="$(python3 --version 2>/dev/null || true)"
ffmpeg_version="$(ffmpeg -version 2>/dev/null | head -n 1 || true)"
faster_whisper_version="$("$repo_root/.venv/bin/python" -m pip show faster-whisper 2>/dev/null | awk -F': ' '/^Version:/{print $2}')"
vosk_version="$("$repo_root/.venv/bin/python" -m pip show vosk 2>/dev/null | awk -F': ' '/^Version:/{print $2}')"

unitree_sdk2_sha="$(git -C "$wsl_root/downloads/unitree/unitree_sdk2" rev-parse --short HEAD 2>/dev/null || true)"
unitree_sdk2_python_sha="$(git -C "$wsl_root/downloads/unitree/unitree_sdk2_python" rev-parse --short HEAD 2>/dev/null || true)"
unitree_ros2_sha="$(git -C "$wsl_root/downloads/unitree/unitree_ros2" rev-parse --short HEAD 2>/dev/null || true)"
unitree_mujoco_sha="$(git -C "$wsl_root/downloads/unitree/unitree_mujoco" rev-parse --short HEAD 2>/dev/null || true)"

cert_path="${wsl_root}/certs/mobile_local/cert.pem"
cert_subject=""
cert_san=""
if [[ -f "$cert_path" ]]; then
  cert_subject="$(openssl x509 -in "$cert_path" -noout -subject 2>/dev/null || true)"
  cert_san="$(openssl x509 -in "$cert_path" -noout -ext subjectAltName 2>/dev/null | tail -n +2 | xargs || true)"
fi

glx_renderer="$(glxinfo -B 2>/dev/null | awk -F': ' '/OpenGL renderer string/{print $2; exit}' || true)"

{
  printf '# WSL preflight report\n\n'
  printf '## Generated\n\n'
  printf -- '- UTC: `%s`\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf -- '- User: `%s`\n' "$(whoami)"
  printf '\n## Platform\n\n'
  printf -- '- Ubuntu: `%s`\n' "$ubuntu_version"
  printf -- '- Kernel: `%s`\n' "$kernel_version"
  printf -- '- Hostname: `%s`\n' "$hostname_value"
  printf -- '- IPs: `%s`\n' "$ips_value"
  printf -- '- Python: `%s`\n' "$python_version"
  printf -- '- ROS distro: `%s`\n' "${ros_distro:-unknown}"
  printf -- '- FFmpeg: `%s`\n' "$ffmpeg_version"
  printf -- '- GL renderer: `%s`\n' "${glx_renderer:-unknown}"
  printf '\n## ASR runtime\n\n'
  printf -- '- faster-whisper: `%s`\n' "${faster_whisper_version:-not-installed}"
  printf -- '- vosk: `%s`\n' "${vosk_version:-not-installed}"
  printf '\n## Unitree repositories\n\n'
  printf -- '- unitree_sdk2: `%s`\n' "${unitree_sdk2_sha:-missing}"
  printf -- '- unitree_sdk2_python: `%s`\n' "${unitree_sdk2_python_sha:-missing}"
  printf -- '- unitree_ros2: `%s`\n' "${unitree_ros2_sha:-missing}"
  printf -- '- unitree_mujoco: `%s`\n' "${unitree_mujoco_sha:-missing}"
  printf '\n## HTTPS certificate\n\n'
  printf -- '- Subject: `%s`\n' "${cert_subject:-missing}"
  printf -- '- SAN: `%s`\n' "${cert_san:-missing}"
  printf '\n## Paths\n\n'
  printf -- '- WSL root: `%s`\n' "$wsl_root"
  printf -- '- Repo: `%s`\n' "$repo_root"
  printf -- '- Unitree downloads: `%s`\n' "$wsl_root/downloads/unitree"
  printf -- '- Models: `%s`\n' "$wsl_root/downloads/models"
  printf '\n## Manual blockers left\n\n'
  printf -- '- Publish `8443` from Windows to LAN with admin privileges.\n'
  printf -- '- Accept certificate in the mobile browser.\n'
  printf -- '- Connect real `Go2W + D1` and validate firmware, IP and control mode.\n'
} >"$report_path"

echo "Report written to $report_path"

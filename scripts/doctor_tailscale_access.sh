#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="$repo_root/var/host_audit/latest"
mkdir -p "$output_dir"

status="PASS"
checks_file="$(mktemp)"
trap 'rm -f "$checks_file"' EXIT

append_check() {
  local level="$1"
  local name="$2"
  local detail="$3"
  python3 - <<'PY' "$checks_file" "$level" "$name" "$detail"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
records = json.loads(path.read_text(encoding="utf-8")) if path.exists() and path.stat().st_size else []
records.append({"name": sys.argv[3], "status": sys.argv[2], "detail": sys.argv[4]})
path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
PY
  if [[ "$level" == "FAIL" ]]; then
    status="FAIL"
  elif [[ "$level" == "WARN" && "$status" != "FAIL" ]]; then
    status="WARN"
  fi
}

if command -v tailscale >/dev/null 2>&1; then
  append_check "PASS" "command:tailscale" "$(command -v tailscale)"
else
  append_check "WARN" "command:tailscale" "No instalado."
fi

if command -v systemctl >/dev/null 2>&1; then
  if systemctl is-active tailscaled >/dev/null 2>&1; then
    append_check "PASS" "service:tailscaled" "active"
  else
    append_check "WARN" "service:tailscaled" "$(systemctl is-active tailscaled 2>/dev/null || true)"
  fi
fi

if command -v tailscale >/dev/null 2>&1; then
  if status_output="$(tailscale status 2>&1)"; then
    append_check "PASS" "tailscale:status" "$(printf '%s' "$status_output" | sed -n '1p')"
  else
    append_check "WARN" "tailscale:status" "$(printf '%s' "$status_output" | sed -n '1p')"
  fi

  ts_ip="$(tailscale ip -4 2>/dev/null | sed -n '1p' || true)"
  if [[ -n "$ts_ip" ]]; then
    append_check "PASS" "tailscale:ipv4" "$ts_ip"
  else
    append_check "WARN" "tailscale:ipv4" "Sin IP de tailnet; falta login."
  fi
fi

summary_json="$output_dir/tailscale_access_summary.json"
summary_txt="$output_dir/tailscale_access_summary.txt"

python3 - <<'PY' "$checks_file" "$summary_json" "$summary_txt" "$status"
import json
import pathlib
import sys

checks = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
payload = {"overall_status": sys.argv[4], "profile": "tailscale_access", "checks": checks}
pathlib.Path(sys.argv[2]).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
pathlib.Path(sys.argv[3]).write_text("\n".join(f"[{c['status']}] {c['name']}: {c['detail']}" for c in checks) + "\n", encoding="utf-8")
print(json.dumps(payload, ensure_ascii=False, indent=2))
PY

case "$status" in
  PASS) exit 0 ;;
  WARN) exit 2 ;;
  *) exit 1 ;;
esac

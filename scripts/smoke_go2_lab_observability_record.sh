#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-go2-readonly-bag.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

cat >"$tmp_root/topics.txt" <<'EOF'
/frontvideostream
/go2/front_camera/image_raw
/tf
/tfg/go2/command_bridge/status
/tfg/go2/command_bridge/audit
/tfg/go2/motion_safety_state
/tfg/go2/telemetry_status
/arm_Command
/api/sport/request
/unrelated
EOF

export TFG_GO2_SELECTED_TOPICS_FILE="$tmp_root/selected.txt"
"$repo_root/scripts/record_go2_lab_observability.sh" \
  --interface lo \
  --topics-file "$tmp_root/topics.txt" \
  --dry-run >"$tmp_root/output.txt"

grep -Fxq "/frontvideostream" "$tmp_root/selected.txt"
grep -Fxq "/go2/front_camera/image_raw" "$tmp_root/selected.txt"
grep -Fxq "/tf" "$tmp_root/selected.txt"
grep -Fxq "/tfg/go2/command_bridge/status" "$tmp_root/selected.txt"
grep -Fxq "/tfg/go2/command_bridge/audit" "$tmp_root/selected.txt"
grep -Fxq "/tfg/go2/motion_safety_state" "$tmp_root/selected.txt"
grep -Fxq "/tfg/go2/telemetry_status" "$tmp_root/selected.txt"

if grep -Fxq "/arm_Command" "$tmp_root/selected.txt"; then
  echo "[FAIL] El grabador incluyo /arm_Command." >&2
  exit 1
fi
if grep -Fxq "/api/sport/request" "$tmp_root/selected.txt"; then
  echo "[FAIL] El grabador incluyo /api/sport/request." >&2
  exit 1
fi

printf '[PASS] grabador Go2 observabilidad: solo topics read-only del manifiesto.\n'

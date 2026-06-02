#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/tfg-hri-user-study.XXXXXX")"
trap 'rm -rf "$tmp_root"' EXIT

export TFG_HRI_USER_STUDY_ROOT="$tmp_root"

"$repo_root/scripts/audit_hri_user_study_protocol.sh"
"$repo_root/scripts/prepare_hri_user_study_pack.sh" >/tmp/tfg_hri_user_study_pack.log

test -s "$tmp_root/latest/guion_usuario_no_experto.md"
test -s "$tmp_root/latest/hoja_metricas_usuario_no_experto.md"
"${PYTHON:-$repo_root/.venv/bin/python}" - "$tmp_root/latest/summary.json" <<'PY'
from __future__ import annotations

import json
import sys
from pathlib import Path


summary = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert summary["requires_robot_hardware"] is False
assert summary["physical_motion_allowed"] is False
assert summary["tasks"] >= 8
print("[PASS] pack estudio HRI generado sin robot ni movimiento fisico")
PY

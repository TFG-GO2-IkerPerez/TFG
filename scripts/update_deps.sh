#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python3 - "$repo_root" <<'PY'
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

repo_root = Path(sys.argv[1])
manifest_path = repo_root / "deps" / "robot.repos"
data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
for name, meta in data["repositories"].items():
    sha = subprocess.check_output(["git", "ls-remote", meta["url"], "HEAD"], text=True).split()[0]
    meta["version"] = sha

manifest_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
print(json.dumps(data, indent=2, ensure_ascii=False))
PY

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
python -c @"
from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

repo_root = Path(r"$repoRoot")
manifest_path = repo_root / "deps" / "robot.repos"
data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
for meta in data["repositories"].values():
    sha = subprocess.check_output(["git", "ls-remote", meta["url"], "HEAD"], text=True).split()[0]
    meta["version"] = sha
manifest_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
print(manifest_path)
"@

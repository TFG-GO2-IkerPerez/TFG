#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-python3}"

command -v "$python_bin" >/dev/null 2>&1 || {
  printf '[FAIL] Python no disponible para auditar enlaces Markdown: %s\n' "$python_bin" >&2
  exit 1
}

"$python_bin" - <<'PY'
from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

root = Path.cwd()
link_re = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
missing: list[tuple[Path, int, str]] = []

markdown_files = sorted((root / "docs").rglob("*.md"))
readme = root / "README.md"
if readme.exists():
    markdown_files.append(readme)

for path in markdown_files:
    text = path.read_text(encoding="utf-8", errors="ignore")
    for line_no, line in enumerate(text.splitlines(), 1):
        for match in link_re.finditer(line):
            raw = match.group(1).strip()
            if not raw:
                continue
            if raw.startswith("<") and raw.endswith(">"):
                raw = raw[1:-1].strip()
            if raw.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target = raw.split("#", 1)[0]
            if not target or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
                continue
            candidate = (path.parent / urllib.parse.unquote(target)).resolve()
            if not candidate.exists():
                missing.append((path.relative_to(root), line_no, raw))

if missing:
    print("[FAIL] Enlaces Markdown internos rotos:")
    for path, line_no, raw in missing:
        print(f"  - {path}:{line_no} -> {raw}")
    raise SystemExit(1)

print("[PASS] Enlaces Markdown internos de docs/ y README.md correctos.")
PY

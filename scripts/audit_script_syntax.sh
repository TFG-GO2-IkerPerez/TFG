#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

failures=()
checked_shell=0

while IFS= read -r -d '' script_path; do
  checked_shell=$((checked_shell + 1))
  if ! bash -n "$script_path"; then
    failures+=("$script_path")
  fi
done < <(find scripts -type f -name "*.sh" -print0 | sort -z)

if (( ${#failures[@]} > 0 )); then
  printf '[FAIL] Sintaxis bash invalida en %s scripts:\n' "${#failures[@]}" >&2
  printf '  - %s\n' "${failures[@]}" >&2
  exit 1
fi

printf '[PASS] bash -n valido %s scripts shell.\n' "$checked_shell"

if command -v pwsh >/dev/null 2>&1; then
  pwsh -NoProfile -ExecutionPolicy Bypass -File "$repo_root/scripts/audit_script_syntax.ps1"
else
  printf '[SKIP] pwsh no disponible; valida PowerShell con scripts/audit_script_syntax.ps1 en Windows.\n'
fi

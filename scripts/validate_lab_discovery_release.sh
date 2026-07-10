#!/usr/bin/env bash
set -Eeuo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-${repo_root}/.venv/bin/python}"
evidence_root="${TFG_LAB_DISCOVERY_RELEASE_ROOT:-${repo_root}/var/control_center/evidence/lab_discovery_release}"
timestamp="$(date -u +%Y%m%d-%H%M%S)"
run_dir="${evidence_root}/${timestamp}"
smoke_log="${run_dir}/smoke.log"
summary_json="${run_dir}/summary.json"
summary_markdown="${run_dir}/summary.md"
gate_json="${run_dir}/gate.json"
latest_json="${evidence_root}/latest.json"

for command_name in bash date git tee; do
  command -v "${command_name}" >/dev/null 2>&1 || {
    printf '[FAIL] Missing required command: %s\n' "${command_name}" >&2
    exit 2
  }
done
[[ -x "${python_bin}" ]] || {
  printf '[FAIL] Repository Python not found: %s\n' "${python_bin}" >&2
  exit 2
}

cd "${repo_root}"
start_commit="$(git rev-parse HEAD)"
if [[ -n "$(git status --porcelain)" ]]; then
  printf '[FAIL] lab_discovery release gate requires a clean Git worktree.\n' >&2
  exit 2
fi
mkdir -p "${run_dir}"

printf '[TFG] Persistent lab_discovery release gate: %s\n' "${run_dir}"
set +e
set -o pipefail
bash "${repo_root}/scripts/smoke_lab_discovery_hri.sh" 2>&1 | tee "${smoke_log}"
smoke_rc="${PIPESTATUS[0]}"
set -e

if ! bash "${repo_root}/scripts/export_lab_discovery_evidence.sh" \
  --smoke-log "${smoke_log}" \
  --output-dir "${run_dir}"; then
  printf '[FAIL] Could not export lab_discovery evidence.\n' >&2
  exit 2
fi

set +e
"${python_bin}" "${repo_root}/tools/finalize_lab_discovery_release.py" \
  --summary "${summary_json}" \
  --smoke-log "${smoke_log}" \
  --smoke-exit-code "${smoke_rc}" \
  --start-commit "${start_commit}" \
  --start-dirty 0 \
  --output "${gate_json}" \
  --latest "${latest_json}"
gate_rc="$?"
set -e

printf '[INFO] Smoke log: %s\n' "${smoke_log}"
printf '[INFO] Summary JSON: %s\n' "${summary_json}"
printf '[INFO] Summary Markdown: %s\n' "${summary_markdown}"
printf '[INFO] Gate JSON: %s\n' "${gate_json}"
if [[ "${gate_rc}" -eq 0 ]]; then
  printf '[PASS] Lab discovery release evidence: %s\n' "${run_dir}"
else
  printf '[FAIL] Lab discovery release gate failed: %s\n' "${run_dir}" >&2
fi
exit "${gate_rc}"

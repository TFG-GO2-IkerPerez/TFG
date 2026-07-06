# Conventions

Checked on 2026-07-05 from repo config, docs and scripts.

## Code Style

- Python code uses type hints where practical and pytest for regression coverage.
- ROS packages keep standard package boundaries under `ros2_ws/src`.
- Bash scripts use `set -euo pipefail` where possible and shared helpers from `scripts/lib/bootstrap_common.sh`.
- JSON/YAML configs are preferred for HRI graphs, playbooks, contracts, maps and perception policy.
- Public user-facing docs are Spanish-first.

## Operational Rules

- Use `scripts/tfg_control_center.sh` as the product entry point.
- Use `scripts/README.md` as the script catalog before changing operational flows.
- Use focused doctors and smokes after changing scripts, HRI contracts, perception or simulation.
- Keep mock behavior explicitly marked as mock and replaceable.
- Do not execute real robot movement without explicit user confirmation, correct mode and checklist.

## Repository Hygiene

- Do not commit `privado/`, `.env`, `var/`, models, datasets, rosbags, captures or generated evidence.
- Do not add real-looking secrets, even in tests.
- Do not introduce FastDDS; CycloneDDS remains the expected RMW.
- Do not add offline agent tools as ROS runtime dependencies.

## Test Naming And Contracts

- HRI actions use canonical names like `report_status`, `stop`, `go_to_pose`, `take_snapshot` and `emergency_abort_to_safe_zone`.
- `status` may exist as compatibility alias in dialogue code, but tests and playbooks should prefer `report_status`.
- Scan-first and perception readiness should fail closed when data is unavailable.

## Evidence

- `.gitignore`
- `.pre-commit-config.yaml`
- `setup.cfg`
- `pytest.ini`
- `scripts/README.md`
- `scripts/lib/bootstrap_common.sh`
- `docs/governance/10_public_repo_hygiene.md`
- `config/hri/non_expert_utterance_corpus.json`
- `config/hri_playbooks/*.yaml`
- `tests/test_intent_parser.py`
- `tests/test_perception_scan_gate.py`

## Unknowns

- [TODO] Some legacy docs still reference old names or demo-era assumptions; prefer current status docs and tests when conflicts appear.

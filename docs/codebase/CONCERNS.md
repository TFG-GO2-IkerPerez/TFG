# Concerns

Checked on 2026-07-05 from status docs, migration docs and live validation.

## Real-Robot Boundaries

- Real Go2 movement is not validated on this host yet.
- Physical stop is documented and partly implemented as software pathways, but real stop latency and vendor-level behavior still need supervised validation.
- The robot must not inherit large simulation routes. Real actions require mode, checklist, confirmation and emergency-stop readiness.

## Perception Readiness

- YOLO26 is the intended real perception path, but final trained/accepted weights are not committed.
- Runtime must remain offline with respect to models. Any missing model should fail explicitly rather than download during robot operation.
- Perception health unavailable should keep motion-target readiness false.
- Localized coordinates are not enough for hardware readiness unless the source
  is explicitly declared as depth/TF or LiDAR fusion in `perception_bridge`.

## Environment Notes

- Docker is installed and works. The current shell did not inherit the new `docker` group, so commands were validated through `sg docker`. A fresh login should make plain `docker` work.
- The host has both wired-like `enx0000000008cb` and Wi-Fi `wlp4s0` active; DDS lab config currently follows the default route `enx0000000008cb`.
- X11 is active through `DISPLAY=:0`; Wayland is not required for this session.
- `codegraph` MCP is available and indexed on Linux. The active local agent
  context index remains `tools/build_agent_context_index.py`; TurboVec is
  optional and local-only.

## Codebase Drift Found During Stabilization

- `validate_migration_readiness.sh` documented `--quick`, but the script did not accept it. The script now accepts `--quick`.
- `tools/build_agent_context_index.py` did not include the new private migration docs and had a fragile token regex. It now indexes migrated private docs locally.
- `prepare_agent_toolchain.sh` failed hard when `python3-venv` was absent. It now has a non-TurboVec fallback and works with a proper venv once installed.
- NVIDIA doctors initially warned when Ubuntu recommended `nvidia-driver-595-open` but the working driver was `nvidia-driver-595` on the same 595 branch. The doctor/bootstrap now treat that as an equivalent operational state when `nvidia-smi` is healthy.
- Embedded mock campaigns expected legacy `status`; current HRI contract uses `report_status`. The mock expectations now match the current contract.

## Intent Review

- [ASK USER] None at this point. No user decision is required for the current safe/offline stabilization path.

## Evidence

- `docs/status/09_reality_checkpoint_2026-06-26.md`
- `docs/status/KNOWN_ISSUES.md`
- `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`
- `config/perception/yolo26.yaml`
- `config/lab/go2_physical_stop_protocol.json`
- `config/lab/go2_real_adapter_contract.json`
- `scripts/validate_migration_readiness.sh`
- `scripts/prepare_agent_toolchain.sh`
- `tools/build_agent_context_index.py`
- `tools/run_mock_scenarios.py`
- `scripts/doctor_ubuntu_nvidia.sh`
- `scripts/bootstrap_ubuntu_nvidia.sh`

## Unknowns

- [TODO] Physical Go2 validation, real YOLO26 weights, real lab latency and final demo evidence remain outside this automated host setup.

# Testing

Checked on 2026-07-05 from tests, scripts and local validation runs.

## Test Layers

- Unit tests: `pytest` over `tests/`.
- Contract and audit tools: `tools/audit_*`, `tools/export_*`, public repo audit and script syntax audit.
- Mock stack campaigns: `scripts/run_mock_stack.sh` plus `scripts/validate_mock_campaigns.sh`.
- HRI offline release: `scripts/validate_hri_offline_release.sh`.
- Lab discovery smoke: `scripts/smoke_lab_discovery_hri.sh`.
- Host doctors: Ubuntu accelerated host, NVIDIA, ROS graphics, robotics tools, lab network and bootstrap ready.
- Docker/build validation: `scripts/bootstrap_ubuntu_tfg.sh` and `scripts/build_docker_stack.sh`.

## Current Host Validation Notes

- Docker build, mock stack and mock campaigns passed after aligning embedded expectations to canonical `report_status`.
- `doctor_bootstrap_ready.sh --with-mock` passes when run with `sg docker` and the DDS env from `~/.config/tfg/ros_lab.env`.
- `doctor_ubuntu_accelerated_host.sh` passes inside `sg docker`; the current login shell needs relogin to inherit the new `docker` group normally.
- ROS graphics and robotics tools doctors pass on NVIDIA OpenGL.

## Recommended Commands

```bash
source ~/.config/tfg/ros_lab.env
sg docker -c 'bash -lc "source ~/.config/tfg/ros_lab.env && ./scripts/doctor_bootstrap_ready.sh --with-mock"'
sg docker -c './scripts/doctor_ubuntu_accelerated_host.sh'
./scripts/doctor_ubuntu_nvidia.sh
./scripts/doctor_ubuntu_robotics_tools.sh
./scripts/doctor_ros_graphics.sh
TFG_DISCOVERY_SEED=42 TFG_DISCOVERY_MIN_OBJECTS=8 TFG_DISCOVERY_MAX_OBJECTS=8 ./scripts/smoke_lab_discovery_hri.sh
./scripts/validate_hri_offline_release.sh
```

## Evidence

- `pytest.ini`
- `tests/`
- `tools/run_mock_scenarios.py`
- `scripts/validate_mock_campaigns.sh`
- `scripts/validate_hri_offline_release.sh`
- `scripts/smoke_lab_discovery_hri.sh`
- `scripts/doctor_bootstrap_ready.sh`
- `scripts/validate_migration_readiness.sh`
- `var/host_audit/latest/doctor_bootstrap_ready_summary.json`
- `var/mock_reports/latest.json`

## Unknowns

- [TODO] Full physical Go2 validation is intentionally not executed in agent automation.
- [TODO] Graphical smoke with real GNOME windows may require local desktop focus and should be repeated manually if visual evidence is needed.

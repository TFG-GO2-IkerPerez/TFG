# Structure

Checked against current source on 2026-07-14.

## Top Level

- `scripts/`: product launchers, safe lab workflows, doctors, smokes and
  release gates.
- `ros2_ws/src/`: ROS applications, core policies, bridges and mocks.
- `config/`: HRI contracts, maps, perception policy and Go2 activation/stop
  contracts.
- `tests/`: unit, contract, API and smoke-script regression tests.
- `docs/`: product, operations, governance and architecture documentation.
- `tools/`: local audits, evaluation and diagnostics.
- `var/`: generated local state, logs and evidence pointers; not source truth.
- `privado/`: ignored private working material.

## Execution Ownership

- `ros2_ws/src/apps/control_center/`: Control Center lifecycle and status
  aggregation. `supervisor.py` starts simulation and reads local gate results.
- `ros2_ws/src/apps/voice_gateway/`: FastAPI HRI service. `app.py` owns the
  HTTP routes; `semantic_interpreter.py` owns non-actuating candidate creation;
  `dialogue_manager.py` owns closed dialogue transitions.
- `ros2_ws/src/core/task_manager/`: `manager.py` owns safety-to-runtime
  execution; `live_motion_safety.py` and `motion_safety_gate.py` own live
  motion readiness and barrier decisions.
- `ros2_ws/src/core/safety_supervisor/`: command-level admission and
  confirmations before runtime delegation.
- `ros2_ws/src/bridges/perception_bridge/`: scan, inventory, health and target
  readiness.
- `ros2_ws/src/bridges/go2_bridge/`: guarded Go2 integration boundary.
- `ros2_ws/src/mocks/mock_hw/`: simulation-only hardware behavior.

## Gate And Evidence Paths

- `scripts/validate_hri_offline_release.sh` writes the latest offline release
  result under `var/hri_offline_release/`.
- `scripts/go2_lab_static_readiness.sh` writes a read-only readiness report
  under `var/go2_lab_safe/`.
- The Control Center reads only those expected local paths and reports absent
  or invalid evidence instead of assuming success.
- `config/lab/go2_real_adapter_contract.json` and
  `config/lab/go2_physical_stop_protocol.json` define the physical-lab gates;
  they do not mark those gates as completed.
- `config/lab/go2_command_set_approval.schema.json` defines the private,
  expiring approval needed by a future SDK2 non-stop path; no approval artifact
  belongs in the repository.

## Pending Evidence

- [TODO] Populate physical-lab evidence only through a supervised Go2 session.

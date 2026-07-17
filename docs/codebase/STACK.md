# Stack

Checked against current source on 2026-07-14.

## Runtime

- Python 3.10 and FastAPI provide the Voice Gateway and Control Center HTTP
  services.
- ROS 2 Humble with `rmw_cyclonedds_cpp` is the intended robotics runtime.
- Gazebo classic, Nav2, RViz2 and mock hardware support simulation workflows.
- `TaskManager` selects a mock runtime for simulation and `UnitreeRealRuntime`
  only for named hardware modes.

## Core Packages

- `voice_gateway`: dialogue endpoints, semantic schema/interpreter and runtime
  status views.
- `control_center`: operator UI, lifecycle supervisor and local gate-artifact
  summaries.
- `intent_parser`: canonical command parsing.
- `safety_supervisor`: command admission and confirmation requirements.
- `task_manager`: safety-to-runtime orchestration and execution outcomes.
- `perception_bridge`: inventory, health and scan/target readiness.
- `go2_bridge`: guarded real-adapter and telemetry boundary; SDK2 remains
  dry-run unless HMAC, approval and physical gates are satisfied.
- `mock_hw`: non-physical simulation runtime.

## Local Tooling

- `scripts/` contains launchers, doctors, smokes and release gates.
- `tools/` contains audit, diagnostic and evaluation helpers.
- `var/` stores local runtime artifacts such as offline-release and Go2 static
  readiness results. It is not a source-controlled evidence store.
- `.venv` is the preferred local Python environment for repository checks.

## Not Runtime Dependencies

- CodeGraph and local agent-context tooling are development aids, not ROS
  runtime dependencies.
- Optional semantic model services are bounded by the interpreter contract;
  they do not control ROS or `TaskManager`.

## Pending Evidence

- [TODO] Physical Go2 stop, bridge, motion and navigation validation remains a
  supervised lab activity, outside this stack description.

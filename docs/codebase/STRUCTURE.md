# Structure

Checked on 2026-07-05 from the repository tree and script catalog.

## Top Level

- `README.md`: project entry point and high-level workflows.
- `scripts/`: operational entry points, bootstrap scripts, doctors, smokes and release gates.
- `ros2_ws/src/`: ROS 2 workspace with apps, bridges, core packages, interfaces and mocks.
- `config/`: HRI graphs/playbooks, Gazebo worlds, Nav2 configs, perception configs, maps, RViz views and Go2 lab contracts.
- `docs/`: architecture, operations, status, user docs, governance and delivery material.
- `compose/` and `docker/`: Docker Compose profiles and image definitions.
- `tools/`: audits, context indexing, dataset checks, mock scenarios and diagnostics.
- `deps/`: pinned external robotics repositories.
- `privado/`: local private migration/context material, ignored by Git.
- `var/`: generated diagnostics, indices, reports, logs and evidence, ignored by Git.

## Key Entry Points

- `scripts/tfg_control_center.sh`: canonical product UI launcher.
- `scripts/run_mock_stack.sh`: local mock stack.
- `scripts/build_docker_stack.sh`: image build gate.
- `scripts/validate_hri_offline_release.sh`: offline HRI release gate.
- `scripts/smoke_lab_discovery_hri.sh`: main lab discovery simulation smoke.
- `scripts/doctor_ubuntu_accelerated_host.sh`: accelerated host doctor.
- `scripts/validate_migration_readiness.sh`: migration/readiness gate.

## ROS Layout

- `ros2_ws/src/apps/control_center`: Control Center app and supervisor.
- `ros2_ws/src/apps/voice_gateway`: FastAPI voice/HRI gateway, static UI and dialogue logic.
- `ros2_ws/src/core/intent_parser`: natural-language command parsing.
- `ros2_ws/src/core/safety_supervisor`: safety policy for parsed commands.
- `ros2_ws/src/core/task_manager`: command execution orchestration.
- `ros2_ws/src/bridges/perception_bridge`: YOLO/perception bridge and scan gate.
- `ros2_ws/src/bridges/go2_bridge`: gated Go2 real adapter contracts.
- `ros2_ws/src/bridges/go2_video_bridge`: Go2 camera/video host bridge support.
- `ros2_ws/src/mocks/mock_hw`: mock hardware for simulation and contract validation.

## Generated And Local-Only Areas

- `.venv/`, `.deps/`, `var/`, `privado/`, ROS build/install/log outputs, models, rosbags and captures are local-only.
- Agent context indices are generated under `var/agent_context/latest`.
- Audit bundles are generated under `var/diagnostics/bundles`.

## Evidence

- `scripts/README.md`
- `.gitignore`
- `compose/compose.yaml`
- `deps/robot.repos`
- `docs/governance/10_public_repo_hygiene.md`
- `docs/operations/13_Migracion_portatil_ubuntu_nuevo.md`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/app.py`
- `ros2_ws/src/apps/control_center/control_center/supervisor.py`

## Unknowns

- [TODO] Some generated evidence in `var/` is intentionally ephemeral; only the latest local audit bundle is meaningful for this host.

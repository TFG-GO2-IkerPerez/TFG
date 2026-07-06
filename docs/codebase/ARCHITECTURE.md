# Architecture

Checked on 2026-07-05 from architecture docs, status docs and runtime scripts.

## Product Shape

The project is an HRI laboratory assistant for non-expert users. The canonical UI is the Control Center. The old `/demo` gateway surface remains as compatibility and advanced panel.

The main final-use mode is `lab_discovery`: open laboratory, scan-first behavior, nearby objects, inventory, ambiguity handling and visual target navigation.

## Main Flow

1. User interacts through the Control Center or Voice Gateway.
2. Voice Gateway parses natural language through the intent parser and dialogue manager.
3. HRI graph and playbooks constrain candidate actions, confirmations, recovery and suggestions.
4. Safety supervisor and scan gate block unsafe or under-specified actions.
5. In simulation, task manager and mock/sim adapters execute ROS actions and publish state.
6. In real robot preparation, Go2 adapters remain gated by mode, checklist, confirmation and emergency stop paths.
7. Perception bridge publishes inventory/health and blocks motion to visual targets until scan/perception readiness is explicit.

## Safety Model

- Real movement is not inherited blindly from simulation.
- Physical robot actions must pass mode, checklist, confirmation and stop/abort guards.
- `lab_discovery` requires scan-first and inventory review before target-dependent actions.
- Hardware target-dependent actions require `motion_ready_count > 0`: a visual
  box with untrusted spatial source remains informational and does not unlock
  movement.
- Person handling and unknown commands are blocked or routed through safe dialogue.
- Emergency stop and interruption commands stay priority commands.

## Perception Model

- YOLO26/perception is the real physical-robot path.
- Runtime must not download models on hot paths or depend on internet.
- `config/perception/yolo26.yaml` points at local assets and enforces missing-model behavior.
- `perception_bridge` separates backends, scan gate, health and detections.
- The inventory contract exposes `motion_target_ready` per object and
  `motion_ready_count` in the summary; only depth/TF or LiDAR-declared spatial
  sources count for hardware motion readiness.

## Agent Tooling Boundary

- TurboVec and local context indices are offline agent/evaluation tooling only.
- Agent indices must not be imported by ROS nodes or robot contracts.
- Private context may be indexed locally, but never committed.

## Evidence

- `docs/architecture/01_system_architecture.md`
- `docs/architecture/09_scan_first_gate.md`
- `docs/architecture/06_real_movement_safety.md`
- `docs/status/09_reality_checkpoint_2026-06-26.md`
- `docs/usuario/36_Centro_Control_TFG.md`
- `docs/usuario/37_Supergrafo_HRI_y_utilidades_simulacion.md`
- `config/hri/proactive_assistant_graph.json`
- `config/hri/dialogue_playbooks.json`
- `config/lab/go2_real_adapter_contract.json`
- `config/lab/go2_physical_stop_protocol.json`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/dialogue_manager.py`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/scan_first.py`
- `ros2_ws/src/bridges/perception_bridge/perception_bridge/scan_gate.py`
- `ros2_ws/src/bridges/perception_bridge/perception_bridge/contracts.py`

## Unknowns

- [TODO] Real Go2 physical validation is still blocked until supervised lab tests are performed.
- [TODO] Final real-lab perception weights and latency reports must be produced outside Git and referenced as local evidence.

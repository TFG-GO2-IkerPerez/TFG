# Concerns

Checked against current source on 2026-07-14.

## Physical-Robot Claims Are Not Yet Justified

- The Go2 adapter is implemented as a gated strategy, not as proof of a safe
  physical deployment.
- `HARDWARE_SAFE_LAB` is intentionally non-actuating by default. A configured
  hardware mode is not permission to move.
- The physical-stop protocol says the vendor physical stop requires supervised
  validation. Host logical abort is explicitly not a validated E-stop.
- The command-set/firmware approval is a private, expiring artifact tied to the
  allowlist and corroborating evidence. It has not been recorded for a
  supervised physical session; command identifiers and firmware behavior remain
  real-robot verification work.
- HMAC authority, freshness and anti-replay protect a future non-stop SDK2
  envelope, but do not validate the vendor transport or physical response.
- No documentation should convert a passing static/read-only check into proof
  of real motion, navigation or stop latency.

## Motion And Perception Fail Closed

- `LiveMotionSafetyState` requires fresh odometry, scan, health, link, motion
  mode and a valid geofenced pose before it reports hardware movement ready.
- Mapped modes additionally require usable localization quality for navigation.
- `MotionSafetyGate` may block for stale odometry, obstacle interlock, health,
  link, geofence, motion mode, rate limit or localization quality.
- Perception target data remains informational until its motion-readiness
  contract is satisfied; target selection alone does not authorize motion.

## HRI And Optional Models

- Semantic candidates are evidence, not execution requests. The interpreter
  cannot call `TaskManager` or publish ROS.
- Optional local/cloud semantic backends can fall back to deterministic rules.
  A provider status must be reported as observed at runtime; it is not safe to
  infer an active optional model from configuration alone.
- Semantic recovery is constrained to canonical text re-parsed by the closed
  parser. Safety and confirmation checks still occur on the execution path.

## Operational Boundaries

- Simulation smokes are deliberately isolated: they require `SIMULATION`,
  disable all Go2 real-control flags, constrain ROS to localhost and reject a
  pre-existing demo or Gazebo session.
- The Control Center can display a latest offline-release or static-readiness
  artifact, but it reports `missing` or `invalid` when the local evidence is
  absent or malformed. It must not invent a green status.
- Generated evidence under `var/` is local runtime data. It needs review in
  the session that produced it and is not repository proof by itself.

## Evidence

- `ros2_ws/src/core/task_manager/task_manager/live_motion_safety.py`
- `ros2_ws/src/core/task_manager/task_manager/motion_safety_gate.py`
- `ros2_ws/src/apps/control_center/control_center/supervisor.py`
- `scripts/smoke_lab_discovery_hri.sh`
- `scripts/go2_lab_static_readiness.sh`
- `config/go2/action_allowlist.yaml`
- `config/lab/go2_real_adapter_contract.json`
- `config/lab/go2_physical_stop_protocol.json`

## Pending Evidence

- [TODO] Perform and record the supervised physical Go2 validation campaign.

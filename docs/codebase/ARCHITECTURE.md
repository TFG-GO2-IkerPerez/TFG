# Architecture

Checked against current source on 2026-07-14. This document describes code
contracts and local release gates; it is not evidence that a physical Go2 has
been validated.

## Product Boundary

The Control Center is the canonical operator UI. The Voice Gateway is the HRI
HTTP service and retains the `/demo` surface as a compatibility and advanced
panel. `lab_discovery` is the primary demo workflow: scan first, build a
perception inventory, resolve ambiguity, then propose target-dependent work.

## HRI And Execution Flow

1. The Control Center starts a selected simulation and exposes its observed
   state, diagnostics and latest release artifacts. It tears down an active
   runtime before changing to simulation.
2. The Voice Gateway accepts dialogue through `POST /api/dialogue-turn`.
   `DialogueManager` produces the closed-graph turn and the route attaches a
   `semantic_interpreter` evidence object to the response.
3. `POST /api/semantic-interpret` is an independent interpretation endpoint.
   It returns a schema-validated semantic candidate, validation result,
   provider state and context snapshot. Its execution fields explicitly report
   `may_publish_ros: false`, `may_call_task_manager: false` and
   `executed: false`.
4. `SemanticInterpreter` starts from deterministic rules. Optional local or
   cloud backends must produce policy- and schema-valid candidates; unavailable
   or rejected optional backends fall back to rules. The interpreter itself
   cannot publish ROS or call `TaskManager`.
5. A command that is actually selected for execution reaches `TaskManager`.
   It evaluates `SafetySupervisor`, enforces required confirmations, and only
   then delegates to the selected runtime. A runtime failure produces a
   `safe_blocked` outcome rather than an executed command.

The semantic attachment may support a controlled reparse of unknown language,
but it does not bypass the closed intent parser, safety decision, confirmation
or runtime path.

## Runtime Modes

`TaskManager` chooses `MockHardwareRuntime` for `SIMULATION` and
`UnitreeRealRuntime` only for hardware profile modes. The action contract
reports the current target mode, deployment profile and real-profile flags.

- `SIMULATION` permits Gazebo/Go2 visual base motion and Nav2 on the demo map;
  the Z1 arm is a simulation-only D1-T proxy. TurtleBot3 is an explicit
  `turtlebot_legacy` fallback profile.
- `HARDWARE_SAFE_LAB` is read-only by default: vision may be observed, while
  base motion, navigation and arm control are blocked until their independent
  conditions are met.
- The Go2 adapter contract defaults to no control publishing. Its supervised
  ROS transport is restricted to `/tfg/go2/high_level_command`, requires an
  explicit supervised-publish flag and a passing physical-gate report. Direct
  vendor-topic publishing is forbidden by the contract.
- The command bridge defaults to `dry_run`. Its SDK2 `Move` path is bounded and
  requires live safety, profile/gate evidence, anti-replay, HMAC envelope
  authority and a private expiring command-set approval. The approval and
  supervised physical validation are still pending; implementation is not
  physical evidence.

## Live Motion Safety

`LiveMotionSafetyState` provides a non-actuating, fail-closed view to the
operator surfaces. It tracks odometry freshness, forward scan/interlock,
robot health, link watchdog, motion mode, pose/geofence and, for mapped
hardware modes, localization quality. Its readiness payload exposes movement
and navigation decisions with blocking reasons and observed-input flags.

`MotionSafetyGate` composes those barriers for a move attempt. Movement is
allowed only if every configured barrier permits it. Mapped navigation adds
localization quality. `StopMove` is always allowed and is deliberately kept
outside the motion barriers.

The Voice Gateway publishes this observation through
`GET /api/runtime/motion-safety`; this endpoint reports the monitor/store state
and does not actuate the robot.

## Go2 Validation Status

The implementation contains a gated `UnitreeRealRuntime` and read-only Go2
tooling. It does not establish a validated physical stop or safe movement.
The physical-stop protocol still labels the vendor stop as requiring supervised
validation, the host logical abort as not a physical stop, and a future runtime
stop as pending vendor-contract review. The adapter contract marks required
physical gates, including the stop path, as unvalidated.

## Evidence

- `ros2_ws/src/apps/voice_gateway/voice_gateway/app.py`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/semantic_interpreter.py`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/dialogue_manager.py`
- `ros2_ws/src/core/task_manager/task_manager/manager.py`
- `ros2_ws/src/core/task_manager/task_manager/live_motion_safety.py`
- `ros2_ws/src/core/task_manager/task_manager/motion_safety_gate.py`
- `config/lab/go2_real_adapter_contract.json`
- `config/lab/go2_physical_stop_protocol.json`
- `config/lab/go2_command_set_approval.schema.json`

## Pending Evidence

- [TODO] Supervised physical-lab validation of the vendor stop path, runtime
  stop behavior, real motion limits, bridge message contract and latency.
- [TODO] Real Go2 perception, localization, map/TF and navigation evidence.

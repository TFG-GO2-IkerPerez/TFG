# Integrations

Checked against current source on 2026-07-14.

## Control Center And Voice Gateway

- `scripts/tfg_control_center.sh` starts the canonical Control Center.
- The Control Center supervisor starts/stops simulation, exposes gateway
  health, emergency-stop state and snapshots of local release artifacts.
- The Voice Gateway exposes `/api/dialogue-turn`, `/api/semantic-interpret`,
  `/api/runtime/motion-safety`, `/api/action-contract` and
  `/api/go2-real-adapter-contract`.
- Semantic schema metadata is available at
  `/api/semantic-interpreter-candidate-schema`. The endpoint describes an
  optional interpreter contract and does not grant execution authority.

## ROS, Simulation And Safety

- ROS 2 Humble and CycloneDDS are the intended runtime baseline.
- The simulated HRI path uses the mock runtime and demo launchers. The
  `lab_discovery` smoke forces simulation mode, local-only ROS and disabled
  real-control flags before starting its owned session.
- `LiveMotionSafetyState` receives operational observations and exports a
  decision/readiness view. `MotionSafetyGate` is the policy composition point
  for motion and navigation barriers.

## Unitree Go2 Bridge

- The real runtime is a guarded integration behind
  `config/lab/go2_real_adapter_contract.json`.
- Static readiness uses `scripts/go2_lab_static_readiness.sh`. Its declared
  contract is read-only: no movement topic, movement service or robot-internal
  modification.
- `scripts/go2_lab_day.sh` organizes offline release, rehearsal, evidence,
  static-readiness and read-only operator sessions. It states that it does not
  enable real movement.
- The implemented bridge maps a versioned high-level envelope to a bounded
  SDK2 `StopMove`/`Move` set, with status and audit observations. Non-stop
  messages remain blocked without HMAC authority, a fresh command-set approval,
  live gates and supervised physical validation; no field session is claimed.

## Optional Semantic Providers

- The interpreter supports deterministic rules plus optional local-loopback or
  cloud providers. Candidates are validated against the semantic schema and
  policy before use as non-actuating evidence.
- Provider outages, invalid output or policy rejection fall back to rules.

## Evidence

- `ros2_ws/src/apps/control_center/control_center/supervisor.py`
- `ros2_ws/src/apps/voice_gateway/voice_gateway/app.py`
- `scripts/tfg_control_center.sh`
- `scripts/go2_lab_static_readiness.sh`
- `scripts/go2_lab_day.sh`
- `config/lab/go2_real_adapter_contract.json`

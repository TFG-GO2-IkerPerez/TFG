# Conventions

Checked against current source on 2026-07-14.

## Safety And HRI Contracts

- Treat semantic interpretation as non-actuating data. New semantic backends
  must keep `may_publish_ros` and `may_call_task_manager` false.
- Preserve the execution order: closed parser/dialogue policy, safety decision,
  confirmation, `TaskManager`, runtime strategy. Do not add a shortcut from an
  LLM, UI or bridge to a robot-control topic.
- Keep unknown or ambiguous language in clarification/recovery flows. Any
  recovery text must be re-parsed by the canonical rule parser.
- Fail closed when freshness, scan, health, link, mode, pose/geofence or
  localization evidence is unavailable. Keep stop outside motion-blocking
  barriers.

## Runtime Modes

- Make `SIMULATION` and hardware profiles explicit. Simulation permissions are
  not inherited by a hardware profile.
- Keep real-control flags disabled by default. A Go2 read-only or static
  readiness workflow must not publish movement commands.
- Route an enabled supervised Go2 command only through the reviewed high-level
  bridge envelope. Do not publish guessed or direct vendor commands.
- Treat the command-set approval as private, expiring and pending until a
  supervised session records it. HMAC authority and anti-replay are required
  for a future non-stop SDK2 envelope; neither proves physical behavior.
- Do not describe host abort or process shutdown as a physical E-stop.

## Documentation And Evidence

- State whether a claim is sourced from code, a local artifact or a supervised
  lab observation. Do not promote a static check to physical validation.
- Reference source paths and stable endpoint or script names where possible.
- Keep `privado/`, `.env`, `var/`, models, datasets, rosbags and captures out
  of public versioned documentation unless their publication has been reviewed.
- The Control Center is the canonical UI; `/demo` is compatibility/advanced.

## Test And Script Practice

- Use the repository `.venv` for Python checks when available.
- Run simulation smokes sequentially: their launchers own processes and refuse
  to disturb a pre-existing session.
- Keep release checks offline and non-actuating. A physical lab session needs
  its own supervised, recorded gate evidence.

## Evidence

- `ros2_ws/src/apps/voice_gateway/voice_gateway/semantic_interpreter.py`
- `ros2_ws/src/core/task_manager/task_manager/manager.py`
- `scripts/smoke_lab_discovery_hri.sh`
- `scripts/go2_lab_day.sh`
- `config/lab/go2_real_adapter_contract.json`

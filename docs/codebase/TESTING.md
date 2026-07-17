# Testing

Checked against current source on 2026-07-14.

## Test Layers

- Unit and contract tests run with `pytest` from `tests/`.
- The fast offline HRI release gate validates JSON contracts, focused parser,
  safety, TaskManager, Go2-contract, HRI-contract and Voice Gateway tests,
  then runs ASR, semantic, GPU, perception, baseline and TTS checks.
- `scripts/smoke_semantic_interpreter_contract.sh` validates rules and optional
  backend fallback through the API. It asserts that the schema forbids ROS
  publishing and finishes without executing ROS actions.
- `scripts/smoke_lab_discovery_hri.sh` launches an owned headless simulation,
  verifies scan-first workflow behavior and cleans up its gateway and Gazebo
  processes. It rejects non-simulation and real-control settings.
- `scripts/smoke_tfg_control_center.sh` exercises the Control Center launcher
  and its runtime/diagnostic contracts.
- `scripts/go2_lab_static_readiness.sh` is a read-only physical-network and
  observability audit, not a motion test.

## Recommended Non-Actuating Checks

```bash
PYTHON=.venv/bin/python ./scripts/smoke_semantic_interpreter_contract.sh
./scripts/validate_hri_offline_release.sh
TFG_DISCOVERY_SMOKE_SEED=42 \
  TFG_DISCOVERY_SMOKE_OBJECT_COUNT=8 \
  ./scripts/smoke_lab_discovery_hri.sh
./scripts/go2_lab_static_readiness.sh --no-preflight --no-probe
```

Run the simulation checks sequentially. They intentionally refuse to take over
an existing gateway or Gazebo session.

## Release Artifacts

The offline release gate writes `var/hri_offline_release/latest.json`; the
Control Center reads it and displays passed/failed check names. The Go2 static
readiness script writes a pointer and summary under `var/go2_lab_safe/`; the
Control Center validates that the pointer remains under that directory before
using it.

## Documentation Checks

There is no dedicated Markdown linter that targets `docs/codebase/`. The
available checks are `scripts/audit_docs_links.sh` for local Markdown links and
`git diff --check` for whitespace/errors in the edited Markdown. They validate
structure, not runtime or physical-lab claims.

## Pending Evidence

- [TODO] A passing offline, simulation or read-only readiness check does not
  validate physical Go2 movement, physical stopping, vendor bridge semantics,
  localization or latency. Those require supervised lab evidence.

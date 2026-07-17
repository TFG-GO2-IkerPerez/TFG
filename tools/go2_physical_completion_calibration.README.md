# Go2 physical-completion calibration evidence

`go2_physical_completion_calibration.py` is a local, non-actuating workflow. It
does not import ROS clients, use the network, contact the robot, or issue movement.
It only reads private files and atomically writes private JSON artifacts.

The three commands are intentionally separate:

1. `prepare` hashes existing evidence and writes an **unapproved, unsigned** draft.
2. `sign` requires an explicit operator action and a private key.
3. `verify` recomputes every evidence hash and delegates calibration validation to
   `go2_bridge.physical_completion.load_physical_completion_policy`.

## Private layout

Use a same-UID directory with mode `0700`. Evidence, measurements, keys,
manifests, drafts, and calibrations must be regular files with mode `0400` or
`0600`. Symlinks, special files, empty files, traversal, files outside
`manifest.parent`, and over-limit bundles are rejected.

```bash
install -d -m 0700 privado/go2-calibration/run-001/evidence
chmod 0600 privado/go2-calibration/run-001/evidence/*
chmod 0600 privado/go2-calibration/run-001/measurements.json
```

`measurements.json` contains exactly the six calibration sections
`odometry`, `stationary`, `tolerances`, `physical_completion`,
`settle_timeout_s`, and `collection`, with the fields and bounds from
`config/lab/go2_physical_completion_calibration.schema.json`.

## Prepare

Package a complete directory recursively:

```bash
python tools/go2_physical_completion_calibration.py prepare \
  --evidence-dir privado/go2-calibration/run-001/evidence \
  --measurements privado/go2-calibration/run-001/measurements.json \
  --manifest privado/go2-calibration/run-001/evidence-manifest.json \
  --draft privado/go2-calibration/run-001/calibration.draft.json
```

Or list each evidence file explicitly by repeating `--evidence-file`:

```bash
python tools/go2_physical_completion_calibration.py prepare \
  --evidence-file privado/go2-calibration/run-001/evidence/odometry.jsonl \
  --evidence-file privado/go2-calibration/run-001/evidence/stop-report.json \
  --measurements privado/go2-calibration/run-001/measurements.json \
  --manifest privado/go2-calibration/run-001/evidence-manifest.json \
  --draft privado/go2-calibration/run-001/calibration.draft.json
```

The manifest schema is
`tfg.go2.physical-completion-evidence-manifest.v1`. Its exact fields are
`schema`, `files`, and `bundle_sha256`. File entries are path-sorted exact
objects containing `path`, `size_bytes`, and `sha256`; paths are relative POSIX
paths below `manifest.parent`.

The draft always has `template=true`, `approved=false`, sentinel identity and
timestamps, and a zero signature. `prepare` never creates an approved artifact.

## Sign explicitly

Create the key outside the evidence directory. The key must contain at least 32
bytes, belong to the current UID, and have mode `0400` or `0600`.

```bash
chmod 0400 /private/path/physical-completion-calibration.key

python tools/go2_physical_completion_calibration.py sign \
  --draft privado/go2-calibration/run-001/calibration.draft.json \
  --manifest privado/go2-calibration/run-001/evidence-manifest.json \
  --measurements privado/go2-calibration/run-001/measurements.json \
  --key-file /private/path/physical-completion-calibration.key \
  --output privado/go2-calibration/run-001/calibration.signed.json \
  --calibration-id go2-run-001 \
  --operator operator-id \
  --profile micro_lab \
  --robot-identity sha256:REPLACE_WITH_64_LOWERCASE_HEX_DIGITS \
  --approved-at 2026-07-15T08:00:00Z \
  --expires-at 2026-07-22T08:00:00Z \
  --key-id physical-completion-2026-01 \
  --confirm-controlled-collection I_CONFIRM_CONTROLLED_PHYSICAL_CALIBRATION_EVIDENCE
```

Before publishing the signed file, `sign` reopens all evidence, checks the draft
and measurements, signs canonical JSON with HMAC-SHA256, and asks the runtime
loader to validate the result. Existing outputs require explicit `--replace`.

## Verify read-only

```bash
python tools/go2_physical_completion_calibration.py verify \
  --calibration privado/go2-calibration/run-001/calibration.signed.json \
  --manifest privado/go2-calibration/run-001/evidence-manifest.json \
  --key-file /private/path/physical-completion-calibration.key \
  --expected-profile micro_lab \
  --expected-robot-identity sha256:REPLACE_WITH_64_LOWERCASE_HEX_DIGITS
```

`verify` temporarily binds the absolute manifest path through
`TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH`, invokes the canonical
loader with the expected profile and robot identity, and independently
recomputes the bundle digest. It does not modify any artifact or runtime state.

# Go2 command-set approval tool

`go2_command_set_approval.py` only reads local files and writes one JSON artifact.
It does not import ROS, connect to a robot, publish a command or change runtime
configuration. All commands fail closed.

## Local artifact

`generate` accepts output paths only below this checkout's `var/` directory. It
requires explicit command-set/API/profile arguments, two private evidence files,
an exact observed LowState `sn` file, a private salt file, explicit identity sample
and freshness limits, and all three exact confirmation phrases shown by `--help`.
The serial file must be private JSON containing exactly `[u32, u32]`; raw serial
values are never included in output, errors, or the approval. Identity is stored
only as the bridge's domain-separated salted SHA-256 pseudonym.
The output is canonical JSON, created atomically with mode `0600`, and valid for at
most 480 minutes. Existing output is not replaced unless `--replace` is explicit.

The tool intentionally does not generate evidence or confirm a robot observation.
Those inputs must already exist under `var/` and must be private files (`0400` or
`0600`).

`--profile` is repeatable and every value must belong to the closed profile set.
Include only profiles physically covered by the supplied evidence; generation
does not infer or widen authorization.

## Read-only identity preparation

Before generating an approval, the operator may validate the private LowState
serial and salt without writing an artifact or contacting ROS/the robot:

```bash
./.venv/bin/python tools/go2_command_set_approval.py prepare-identity \
  --lowstate-serial-file /private/path/observed-lowstate-sn.json \
  --identity-salt-file /private/path/go2-identity-salt \
  --identity-required-samples 3 \
  --identity-max-age-s 1.0
```

The result contains only the pseudonym and the requested latch policy. Do not
put serial values or salt bytes on the command line, in shell history, or in
operator notes. Private inputs must be regular root/current-user-owned files
with mode `0400` or `0600`; the salt must contain 16..1024 bytes after trimming
surrounding whitespace. There is no default identity, sample count, or
freshness window.

## Consumer contract

The artifact schema is `config/lab/go2_command_set_approval.schema.json`. Its
consumer version is `tfg.go2.command-set-approval-consumer.v2`.

Before physical `Move`, runtime and bridge consumers must use the same absolute
approval path and exact allowlist path, then validate:

1. Canonical/private artifact bytes and exact schema fields.
2. Current SHA-256 of the allowlist, command-set id and `StopMove`/`Move` API ids.
3. The active profile is one of the artifact's closed `profiles` entries.
4. LowState-u32 pseudonym, explicit required-sample/freshness policy, firmware,
   evidence hashes and confirmation times.
5. `approved_at <= now < expires_at`, with no future timestamp and an eight-hour
   maximum lifetime.
6. `activation_effect=none`, `ros_used=false` and `movement_commanded=false`.

`verify` is read-only. It recomputes the pseudonym from the private serial and
salt, and rejects a mismatch, non-canonical JSON, unsafe permissions, symlinks,
allowlist/evidence drift, unknown fields, unknown or mismatched profiles/API ids,
future timestamps and expired or overlong approvals. An approval from the former
identity-less contract does not satisfy this v2 artifact schema and must not
authorize an actuating profile.

`verify` requires `--active-profile`; omission or a profile not present in the
artifact fails preflight. A typical read-only verification is:

```bash
python tools/go2_command_set_approval.py verify \
  --allowlist config/go2/action_allowlist.yaml \
  --approval var/approvals/go2-command-set.json \
  --expected-command-set go2_sport_mode_2026_06 \
  --stopmove-api-id 1003 --move-api-id 1008 \
  --profile micro_lab \
  --active-profile micro_lab \
  --lowstate-serial-file /private/path/observed-lowstate-sn.json \
  --identity-salt-file /private/path/go2-identity-salt
```

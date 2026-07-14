from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/run_go2_command_bridge.sh"
STATIC_READINESS = ROOT / "scripts/go2_lab_static_readiness.sh"
LAB_DAY = ROOT / "scripts/go2_lab_day.sh"
GATE_EVIDENCE = ROOT / "scripts/go2_lab_gate_evidence.sh"
REQUIRED_SAFE_GATES = (
    "vendor_control_contract_reviewed",
    "physical_stop_path_validated",
    "rosbag_observability_active",
    "clear_micro_area_marked",
    "supervisor_present",
)


def _canonical_utc(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _write_private(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.chmod(0o600)
    return path


def _command_set_approval(
    tmp_path: Path,
) -> tuple[Path, tempfile.TemporaryDirectory[str]]:
    var_root = ROOT / "var"
    var_root.mkdir(parents=True, exist_ok=True)
    evidence_directory = tempfile.TemporaryDirectory(
        prefix="pytest-command-bridge-preflight-",
        dir=var_root,
    )
    evidence_root = Path(evidence_directory.name)
    stop_evidence = _write_private(
        evidence_root / "stopmove.json", b'{"result":"confirmed"}\n'
    )
    move_evidence = _write_private(
        evidence_root / "move.json", b'{"bounded":true,"result":"confirmed"}\n'
    )
    allowlist = ROOT / "config/go2/action_allowlist.yaml"
    approved_at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(
        minutes=1
    )
    expires_at = approved_at + timedelta(minutes=60)
    payload = {
        "schema": "tfg.go2.command-set-approval.v2",
        "approval_id": "pytest-managed-launcher",
        "approved": True,
        "approved_at": _canonical_utc(approved_at),
        "expires_at": _canonical_utc(expires_at),
        "approved_by": "pytest-supervisor",
        "command_set": "go2_sport_mode_2026_06",
        "allowlist_sha256": hashlib.sha256(allowlist.read_bytes()).hexdigest(),
        "api_ids": {"StopMove": 1003, "Move": 1008},
        "profiles": ["micro_lab"],
        "robot": {
            "model": "Go2",
            "identity": "sha256:" + "7" * 64,
            "identity_scheme": "sha256-salted-v1",
            "identity_version": "lowstate-u32",
            "firmware": "lowstate-u32:12:34",
        },
        "identity_observation": {"required_samples": 2, "max_age_s": 0.5},
        "checks": {
            "stopmove_confirmed": True,
            "bounded_move_confirmed": True,
            "human_approval_confirmed": True,
        },
        "evidence": {
            "StopMove": {
                "api_id": 1003,
                "path": stop_evidence.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(stop_evidence.read_bytes()).hexdigest(),
                "confirmed_at": _canonical_utc(approved_at),
            },
            "Move": {
                "api_id": 1008,
                "path": move_evidence.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(move_evidence.read_bytes()).hexdigest(),
                "confirmed_at": _canonical_utc(approved_at),
                "bounded": True,
            },
        },
        "validity": {"requested_minutes": 60, "maximum_minutes": 480},
        "safety": {
            "activation_effect": "none",
            "ros_used": False,
            "movement_commanded": False,
        },
        "consumer_contract": "tfg.go2.command-set-approval-consumer.v2",
    }
    approval = _write_private(
        tmp_path / "command-set-approval.json",
        (
            json.dumps(
                payload,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii"),
    )
    return approval, evidence_directory


def _physical_completion_calibration(
    tmp_path: Path, *, robot_identity: str
) -> tuple[Path, Path, Path]:
    key = _write_private(tmp_path / "physical-completion.key", b"P" * 32)
    evidence = _write_private(
        tmp_path / "physical-completion-evidence.jsonl",
        b'{"sample":"verified"}\n',
    )
    evidence_files = [
        {
            "path": evidence.name,
            "size_bytes": evidence.stat().st_size,
            "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        }
    ]
    evidence_schema = "tfg.go2.physical-completion-evidence-manifest.v1"
    evidence_digest = hashlib.sha256(
        b"TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_V1\0"
        + json.dumps(
            {"schema": evidence_schema, "files": evidence_files},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    ).hexdigest()
    evidence_manifest = _write_private(
        tmp_path / "physical-completion-evidence-manifest.json",
        json.dumps(
            {
                "schema": evidence_schema,
                "files": evidence_files,
                "bundle_sha256": evidence_digest,
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii"),
    )
    now = datetime.now(timezone.utc).replace(microsecond=0)
    calibration = json.loads(
        (
            ROOT / "config/lab/go2_physical_completion_calibration.template.json"
        ).read_text(encoding="utf-8")
    )
    calibration.update(
        {
            "template": False,
            "approved": True,
            "calibration_id": "pytest-physical-completion",
            "approved_by": "pytest-supervisor",
            "robot_identity": robot_identity,
            "evidence_sha256": evidence_digest,
            "approved_at": _canonical_utc(now - timedelta(minutes=1)),
            "expires_at": _canonical_utc(now + timedelta(days=1)),
        }
    )
    calibration["odometry"].update(
        {
            "frame_id": "odom",
            "child_frame_id": "base_link",
            "sample_count": 12,
            "timestamp_alignment_verified": True,
        }
    )
    calibration["physical_completion"].update(
        {
            "odometry_terminal_zero_verified": True,
            "stop_evidence_verified": True,
        }
    )
    calibration["collection"].update(
        {
            "operator_present": True,
            "emergency_stop_verified": True,
            "ros_used": True,
            "movement_commanded": True,
            "network_configuration_recorded": True,
        }
    )
    calibration["signature"]["key_id"] = "pytest-calibration-key"
    signed = dict(calibration)
    signature = dict(signed["signature"])
    signature.pop("value", None)
    signed["signature"] = signature
    canonical = json.dumps(
        signed, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    calibration["signature"]["value"] = hmac.new(
        key.read_bytes(), canonical, hashlib.sha256
    ).hexdigest()
    path = tmp_path / "physical-completion-calibration.json"
    path.write_text(json.dumps(calibration), encoding="utf-8")
    path.chmod(0o600)
    return path, key, evidence_manifest


def _install_preflight_side_effect_poison(tmp_path: Path, env: dict[str, str]) -> Path:
    poison_root = tmp_path / "preflight-poison"
    poison_root.mkdir()
    marker = tmp_path / "forbidden-preflight-side-effect.txt"
    (poison_root / "sitecustomize.py").write_text(
        """\
import builtins
import os
from pathlib import Path
import socket

marker = Path(os.environ["TFG_PREFLIGHT_SIDE_EFFECT_MARKER"])
original_import = builtins.__import__

def reject(kind):
    marker.write_text(kind + "\\n", encoding="utf-8")
    raise RuntimeError("forbidden preflight side effect: " + kind)

def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name == "rclpy" or name.startswith("rclpy."):
        reject("ros-import:" + name)
    if name == "unitree_sdk2py" or name.startswith("unitree_sdk2py."):
        reject("sdk-import:" + name)
    return original_import(name, globals, locals, fromlist, level)

builtins.__import__ = guarded_import
socket.socket = lambda *args, **kwargs: reject("socket")
""",
        encoding="utf-8",
    )
    env["TFG_PREFLIGHT_SIDE_EFFECT_MARKER"] = str(marker)
    prior_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(poison_root) + (
        os.pathsep + prior_pythonpath if prior_pythonpath else ""
    )
    return marker


def _actuating_gate_report(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    evidence_root = tmp_path / "gate-evidence"
    evidence = tmp_path / "physical-evidence.txt"
    evidence.write_text("presential-test-evidence\n", encoding="utf-8")
    env = os.environ.copy()
    env["TFG_GO2_GATE_EVIDENCE_ROOT"] = str(evidence_root)
    session = "pytest-sdk2-preflight"

    commands = [
        [
            str(GATE_EVIDENCE),
            "init",
            "--session",
            session,
            "--operator",
            "pytest",
            "--profile",
            "HARDWARE_MICRO_LAB",
        ]
    ]
    commands.extend(
        [
            str(GATE_EVIDENCE),
            "record",
            "--session",
            session,
            "--gate",
            gate,
            "--status",
            "PASS",
            "--operator",
            "pytest",
            "--witness",
            "pytest-supervisor",
            "--evidence",
            str(evidence),
        ]
        for gate in REQUIRED_SAFE_GATES
    )
    commands.append(
        [
            str(GATE_EVIDENCE),
            "report",
            "--session",
            session,
            "--profile",
            "HARDWARE_MICRO_LAB",
        ]
    )
    for command in commands:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
    return evidence_root / session / "report_latest.json", evidence, env


def _run_preflight(
    report: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            str(SCRIPT),
            "--preflight-only",
            "--sdk2",
            "--armed",
            "--interface",
            "lo",
            "--domain",
            "0",
            "--gate-report",
            str(report),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )


def test_bridge_launcher_defaults_to_dry_run_and_requires_explicit_sdk2_arm() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert 'backend="dry_run"' in source
    assert 'armed="0"' in source
    assert "--sdk2" in source
    assert "SDK2 exige --armed" in source
    assert "HARDWARE_MICRO_LAB|HARDWARE_MAPPED_LAB|HARDWARE_FULL_LAB" in source
    assert "validate_gate_report" in source
    assert "go2_real_adapter_contract.json" not in source
    assert ".deps/unitree/unitree_sdk2_python" in source
    assert "sdk2_domain=%s ros_domain=%s rmw=%s" in source
    assert 'python_bin="$repo_root/.venv/bin/python"' in source
    assert "active_venv = Path(sys.prefix).resolve()" in source
    assert 'importlib.import_module("rclpy")' not in source
    assert '"rclpy", "std_msgs.msg", "go2_bridge.command_bridge_node"' in source
    assert 'importlib.import_module("unitree_sdk2py.core.channel")' in source
    assert 'bridge_module="go2_bridge.command_bridge"' in source
    assert 'bridge_module="go2_bridge.command_bridge_node"' in source
    assert '"$python_bin" -m "$bridge_module" &' in source
    assert '"$python_bin" -m go2_bridge.command_bridge &' not in source
    assert 'export TFG_TARGET_MODE="$target_mode"' in source
    assert "--preflight-only" in source


def test_bridge_launcher_manages_one_owned_pid_until_python_exits() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "TFG_GO2_BRIDGE_PID_FILE" in source
    assert "TFG_GO2_BRIDGE_LOCK_FILE" in source
    assert "flock -n" in source
    assert "remove_owned_pid_file" in source
    assert 'kill -TERM "$bridge_pid"' in source
    assert 'wait "$bridge_pid"' in source


def test_bridge_launcher_never_embeds_credentials_or_direct_vendor_publish() -> None:
    source = SCRIPT.read_text(encoding="utf-8").lower()

    assert "password=" not in source
    assert "api/sport/request" not in source
    assert "nvidia-smi --gpu-reset" not in source
    assert "sdk2 rechaza tfg_go2_authority_key inline" in source
    assert "unset tfg_go2_authority_key" in source


def test_sdk2_preflight_is_before_ros_and_channel_initialization() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    preflight = source.index("run_sdk2_static_preflight")
    preflight_exit = source.index('if [[ "$preflight_only" == "1" ]]')
    ros_source = source.index('source "$repo_root/scripts/source_ros_env.sh"')
    sdk_import = source.index('importlib.import_module("unitree_sdk2py.core.channel")')
    bridge_start = source.index('"$python_bin" -m "$bridge_module" &')

    assert preflight < preflight_exit < ros_source < sdk_import < bridge_start
    for check in (
        "gate_report_v2",
        "evidence_integrity",
        "authority_keys",
        "telemetry_attestation",
        "command_set_approval",
        "robot_identity_config",
    ):
        assert f'checked("{check}"' in source


def test_sdk2_preflight_fails_closed_without_loading_ros(tmp_path: Path) -> None:
    report = tmp_path / "invalid-gate-report.json"
    report.write_text("{}\n", encoding="utf-8")
    pid_file = tmp_path / "bridge.pid"
    env = os.environ.copy()
    env.update(
        {
            "TFG_TARGET_MODE": "HARDWARE_MICRO_LAB",
            "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
            "TFG_GO2_BRIDGE_LOCK_FILE": str(tmp_path / "bridge.lock"),
            "TFG_GO2_GATE_EVIDENCE_ROOT": str(tmp_path / "gate-evidence"),
        }
    )
    for name in (
        "TFG_GO2_AUTHORITY_KEY",
        "TFG_GO2_AUTHORITY_KEY_FILE",
        "TFG_GO2_AUTHORITY_KEY_ID",
        "TFG_GO2_AUTHORITY_KEY_VERSION",
        "TFG_GO2_AUTHORITY_KEYRING_FILE",
        "TFG_GO2_AUTHORITY_PRODUCER_ID",
        "TFG_GO2_COMMAND_SET_APPROVAL_PATH",
    ):
        env.pop(name, None)

    result = _run_preflight(report, env)

    output = result.stdout + result.stderr
    assert result.returncode != 0
    for check in (
        "gate_report_v2",
        "evidence_integrity",
        "authority_keys",
        "telemetry_attestation",
        "command_set_approval",
        "robot_identity_config",
    ):
        assert f"[FAIL] {check}:" in output
    assert "no se cargo ROS ni se abrio red" in output
    assert "[TFG] Go2 command bridge" not in output
    assert not pid_file.exists()


def test_sdk2_preflight_only_succeeds_without_runtime_side_effects(
    tmp_path: Path,
) -> None:
    report, _evidence, env = _actuating_gate_report(tmp_path)
    approval, approval_evidence = _command_set_approval(tmp_path)
    calibration, calibration_key, calibration_evidence_manifest = (
        _physical_completion_calibration(tmp_path, robot_identity="sha256:" + "7" * 64)
    )
    pid_file = tmp_path / "bridge.pid"
    lock_file = tmp_path / "bridge.lock"
    authority_key = _write_private(tmp_path / "authority.key", b"A" * 32)
    identity_salt = _write_private(
        tmp_path / "identity.salt", b"pytest-private-identity-salt"
    )
    marker = _install_preflight_side_effect_poison(tmp_path, env)
    env.update(
        {
            "TFG_TARGET_MODE": "HARDWARE_MICRO_LAB",
            "TFG_GO2_BRIDGE_PID_FILE": str(pid_file),
            "TFG_GO2_BRIDGE_LOCK_FILE": str(lock_file),
            "TFG_GO2_AUTHORITY_KEY_FILE": str(authority_key),
            "TFG_GO2_AUTHORITY_KEY_ID": "pytest-preflight",
            "TFG_GO2_AUTHORITY_KEY_VERSION": "1",
            "TFG_GO2_AUTHORITY_PRODUCER_ID": "pytest-preflight-producer",
            "TFG_GO2_COMMAND_SET_APPROVAL_PATH": str(approval),
            "TFG_GO2_IDENTITY_SALT_PATH": str(identity_salt),
            "TFG_GO2_IDENTITY_REQUIRED_SAMPLES": "2",
            "TFG_GO2_IDENTITY_MAX_AGE_S": "0.5",
            "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_PATH": str(calibration),
            "TFG_GO2_PHYSICAL_COMPLETION_CALIBRATION_KEY_FILE": str(calibration_key),
            "TFG_GO2_PHYSICAL_COMPLETION_EVIDENCE_MANIFEST_PATH": str(
                calibration_evidence_manifest
            ),
        }
    )
    env.pop("TFG_GO2_AUTHORITY_KEY", None)
    env.pop("TFG_GO2_AUTHORITY_KEYRING_FILE", None)

    try:
        result = _run_preflight(report, env)
    finally:
        approval_evidence.cleanup()

    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "[PASS] robot_identity_config:" in output
    assert "[PASS] physical_completion_calibration:" in output
    assert "[PASS] Preflight SDK2 local completo" in output
    assert "[TFG] Go2 command bridge" not in output
    assert not marker.exists()
    assert not pid_file.exists()
    assert not lock_file.exists()


def test_sdk2_preflight_rehashes_referenced_gate_evidence(tmp_path: Path) -> None:
    report, evidence, env = _actuating_gate_report(tmp_path)
    env["TFG_TARGET_MODE"] = "HARDWARE_MICRO_LAB"
    for name in (
        "TFG_GO2_AUTHORITY_KEY",
        "TFG_GO2_AUTHORITY_KEY_FILE",
        "TFG_GO2_AUTHORITY_KEY_ID",
        "TFG_GO2_AUTHORITY_KEY_VERSION",
        "TFG_GO2_AUTHORITY_KEYRING_FILE",
        "TFG_GO2_AUTHORITY_PRODUCER_ID",
        "TFG_GO2_COMMAND_SET_APPROVAL_PATH",
    ):
        env.pop(name, None)

    valid = _run_preflight(report, env)
    valid_output = valid.stdout + valid.stderr
    assert valid.returncode != 0
    assert "[PASS] gate_report_v2:" in valid_output
    assert "[PASS] evidence_integrity:" in valid_output

    authority_key = tmp_path / "authority.key"
    authority_key.write_bytes(b"A" * 32)
    authority_key.chmod(0o600)
    env.update(
        {
            "TFG_GO2_AUTHORITY_KEY_FILE": str(authority_key),
            "TFG_GO2_AUTHORITY_KEY_ID": "pytest-preflight",
            "TFG_GO2_AUTHORITY_KEY_VERSION": "1",
            "TFG_GO2_AUTHORITY_PRODUCER_ID": "pytest-preflight-producer",
        }
    )
    with_authority = _run_preflight(report, env)
    authority_output = with_authority.stdout + with_authority.stderr
    assert with_authority.returncode != 0
    assert "[PASS] authority_keys:" in authority_output
    assert "[PASS] telemetry_attestation:" in authority_output

    evidence.write_text("tampered-after-report\n", encoding="utf-8")
    tampered = _run_preflight(report, env)
    tampered_output = tampered.stdout + tampered.stderr
    assert tampered.returncode != 0
    assert "[PASS] gate_report_v2:" in tampered_output
    assert "[FAIL] evidence_integrity:" in tampered_output
    assert "modificada o sustituida" in tampered_output
    assert "[TFG] Go2 command bridge" not in tampered_output


def test_static_and_lab_day_expose_local_bridge_preflight_without_prepare_drift() -> (
    None
):
    static_source = STATIC_READINESS.read_text(encoding="utf-8")
    day_source = LAB_DAY.read_text(encoding="utf-8")

    assert "--bridge-preflight" in static_source
    assert "--preflight-only --sdk2 --armed" in static_source
    assert static_source.index(
        'if [[ "$bridge_preflight" == "yes" ]]'
    ) < static_source.index('timestamp="$(date -u')
    assert "bridge-preflight)" in day_source
    assert "run_bridge_preflight" in day_source
    prepare_case = day_source.split("  prepare)", 1)[1].split("  rehearsal)", 1)[0]
    assert "run_bridge_preflight" not in prepare_case


def test_bridge_launcher_embedded_python_blocks_compile() -> None:
    lines = SCRIPT.read_text(encoding="utf-8").splitlines()
    blocks: list[str] = []
    current: list[str] = []
    collecting = False
    for line in lines:
        if not collecting and "<<'PY'" in line:
            collecting = True
            current = []
            continue
        if collecting and line == "PY":
            blocks.append("\n".join(current) + "\n")
            collecting = False
            continue
        if collecting:
            current.append(line)

    assert not collecting
    assert len(blocks) == 2
    for index, block in enumerate(blocks, start=1):
        compile(block, f"run_go2_command_bridge.py#{index}", "exec")

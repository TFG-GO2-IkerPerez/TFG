from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import stat

import pytest
import yaml

from tools.go2_command_set_approval import (
    ApprovalError,
    CLOSED_PROFILES,
    CONSUMER_CONTRACT,
    HUMAN_CONFIRMATION,
    MAX_VALIDITY_MINUTES,
    MOVE_CONFIRMATION,
    SCHEMA,
    STOPMOVE_CONFIRMATION,
    SUPPORTED_API_IDS,
    SUPPORTED_COMMAND_SET,
    _canonical_bytes,
    build_approval,
    build_parser,
    prepare_identity,
    pseudonymize_lowstate_serial,
    verify_approval_file,
    write_approval_atomic,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "config/lab/go2_command_set_approval.schema.json"
NOW = datetime(2026, 7, 14, 10, 30, 0, tzinfo=timezone.utc)
PROFILES = ["micro_lab"]


def _private_file(path: Path, payload: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.chmod(0o600)
    return path


def _allowlist_payload() -> dict[str, object]:
    return {
        "version": "test",
        "command_set": {
            "id": SUPPORTED_COMMAND_SET,
            "verify_on_robot": True,
            "api_ids": {**SUPPORTED_API_IDS, "StandUp": 1004},
        },
        "profiles": {
            "safe_lab": {"allow": ["StopMove"]},
            "micro_lab": {"allow": ["StopMove", "Move"]},
            "mapped_lab": {"allow": ["StopMove", "Move"]},
            "full_lab": {"allow": ["StopMove", "Move"]},
        },
    }


def _write_allowlist(repo: Path, payload: dict[str, object] | None = None) -> Path:
    path = repo / "config/go2/action_allowlist.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(payload or _allowlist_payload(), sort_keys=False),
        encoding="utf-8",
    )
    return path


def _inputs(repo: Path) -> dict[str, Path]:
    return {
        "identity": _private_file(
            repo / "private/lowstate-serial.json", b"[305419896,2596069104]\n"
        ),
        "salt": _private_file(
            repo / "private/salt", b"0123456789abcdef0123456789abcdef"
        ),
        "stop": _private_file(
            repo / "var/evidence/stop.json", b'{"result":"confirmed"}\n'
        ),
        "move": _private_file(
            repo / "var/evidence/move.json", b'{"bounded":true,"result":"confirmed"}\n'
        ),
    }


def _build(repo: Path, **overrides: object) -> tuple[dict[str, object], Path]:
    allowlist = _write_allowlist(repo)
    files = _inputs(repo)
    arguments: dict[str, object] = {
        "allowlist_path": allowlist,
        "approval_id": "lab-session-20260714",
        "approved_by": "operator-pseudonym",
        "command_set": SUPPORTED_COMMAND_SET,
        "api_ids": SUPPORTED_API_IDS,
        "profiles": PROFILES,
        "firmware": "1.1.7-release",
        "lowstate_serial_path": files["identity"],
        "salt_path": files["salt"],
        "identity_required_samples": 3,
        "identity_max_age_s": 1.0,
        "stopmove_evidence_path": files["stop"],
        "stopmove_confirmed_at": NOW - timedelta(minutes=2),
        "move_evidence_path": files["move"],
        "move_confirmed_at": NOW - timedelta(minutes=1),
        "valid_for_minutes": 60,
        "now": NOW,
        "repo_root": repo,
    }
    arguments.update(overrides)
    return build_approval(**arguments), allowlist


def _write_payload(
    repo: Path, payload: dict[str, object], name: str = "approval.json"
) -> Path:
    path = repo / "var/approvals" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_canonical_bytes(payload))
    path.chmod(0o600)
    return path


def _verify(
    repo: Path,
    payload: dict[str, object],
    allowlist: Path,
    *,
    lowstate_serial_path: Path | None = None,
) -> dict[str, object]:
    path = _write_payload(repo, payload)
    return verify_approval_file(
        path,
        allowlist_path=allowlist,
        expected_command_set=SUPPORTED_COMMAND_SET,
        expected_api_ids=SUPPORTED_API_IDS,
        expected_profiles=PROFILES,
        required_profile="micro_lab",
        expected_lowstate_serial_path=lowstate_serial_path
        or repo / "private/lowstate-serial.json",
        identity_salt_path=repo / "private/salt",
        now=NOW,
        repo_root=repo,
    )


def test_schema_is_strict_non_actuating_and_consumer_versioned() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema"]["const"] == SCHEMA
    assert schema["properties"]["consumer_contract"]["const"] == CONSUMER_CONTRACT
    assert schema["properties"]["command_set"]["const"] == SUPPORTED_COMMAND_SET
    assert schema["properties"]["api_ids"]["properties"]["StopMove"]["const"] == 1003
    assert schema["properties"]["api_ids"]["properties"]["Move"]["const"] == 1008
    assert set(schema["properties"]["profiles"]["items"]["enum"]) == CLOSED_PROFILES
    assert (
        schema["properties"]["robot"]["properties"]["identity_version"]["const"]
        == "lowstate-u32"
    )
    assert schema["properties"]["identity_observation"] == {
        "type": "object",
        "additionalProperties": False,
        "required": ["required_samples", "max_age_s"],
        "properties": {
            "required_samples": {"type": "integer", "minimum": 2, "maximum": 100},
            "max_age_s": {"type": "number", "exclusiveMinimum": 0},
        },
    }
    assert schema["properties"]["safety"]["properties"] == {
        "activation_effect": {"const": "none"},
        "ros_used": {"const": False},
        "movement_commanded": {"const": False},
    }


def test_build_pseudonymizes_identity_and_binds_all_inputs(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)

    assert payload["allowlist_sha256"]
    assert payload["command_set"] == SUPPORTED_COMMAND_SET
    assert payload["api_ids"] == SUPPORTED_API_IDS
    assert payload["profiles"] == PROFILES
    assert payload["robot"]["identity"].startswith("sha256:")
    assert "305419896" not in json.dumps(payload)
    assert "2596069104" not in json.dumps(payload)
    assert payload["robot"]["firmware"] == "1.1.7-release"
    assert payload["robot"]["identity_version"] == "lowstate-u32"
    assert payload["identity_observation"] == {
        "required_samples": 3,
        "max_age_s": 1.0,
    }
    assert payload["checks"] == {
        "stopmove_confirmed": True,
        "bounded_move_confirmed": True,
        "human_approval_confirmed": True,
    }
    assert payload["safety"] == {
        "activation_effect": "none",
        "ros_used": False,
        "movement_commanded": False,
    }
    assert (
        _verify(tmp_path, payload, allowlist)["approval_id"] == payload["approval_id"]
    )


def test_identity_pseudonym_changes_with_private_salt(tmp_path: Path) -> None:
    first, _ = _build(tmp_path)
    alternate_salt = _private_file(
        tmp_path / "private/alternate-salt", b"fedcba9876543210fedcba9876543210"
    )
    second, _ = _build(tmp_path, salt_path=alternate_salt)

    assert first["robot"]["identity"] != second["robot"]["identity"]


def test_identity_pseudonym_is_deterministic_and_uses_lowstate_canonicalization(
    tmp_path: Path,
) -> None:
    first, _ = _build(tmp_path)
    second, _ = _build(tmp_path)

    assert first["robot"]["identity"] == second["robot"]["identity"]
    assert first["robot"]["identity"] == pseudonymize_lowstate_serial(
        [305419896, 2596069104],
        salt=b"0123456789abcdef0123456789abcdef",
    )


def test_prepare_identity_never_persists_or_renders_raw_serial(tmp_path: Path) -> None:
    files = _inputs(tmp_path)

    prepared = prepare_identity(
        lowstate_serial_path=files["identity"],
        salt_path=files["salt"],
        identity_required_samples=3,
        identity_max_age_s=1.0,
    )

    rendered = json.dumps(prepared)
    assert prepared["operation"] == "prepared_identity_read_only"
    assert prepared["activation_effect"] == "none"
    assert "305419896" not in rendered
    assert "2596069104" not in rendered
    assert not list((tmp_path / "var").glob("approvals/*.json"))


def test_identity_input_requires_private_salt_and_detects_serial_mismatch(
    tmp_path: Path,
) -> None:
    payload, allowlist = _build(tmp_path)
    files = _inputs(tmp_path)
    files["salt"].chmod(0o644)
    with pytest.raises(ApprovalError, match="permissions"):
        prepare_identity(
            lowstate_serial_path=files["identity"],
            salt_path=files["salt"],
            identity_required_samples=3,
            identity_max_age_s=1.0,
        )
    files["salt"].chmod(0o600)
    mismatch = _private_file(
        tmp_path / "private/other-lowstate-serial.json", b"[1,2]\n"
    )
    with pytest.raises(ApprovalError, match="does not match"):
        _verify(
            tmp_path,
            payload,
            allowlist,
            lowstate_serial_path=mismatch,
        )


def test_legacy_approval_without_lowstate_identity_fails_closed_but_prepare_works(
    tmp_path: Path,
) -> None:
    payload, allowlist = _build(tmp_path)
    payload["robot"].pop("identity")
    with pytest.raises(ApprovalError, match="robot fields are invalid"):
        _verify(tmp_path, payload, allowlist)

    files = _inputs(tmp_path)
    assert prepare_identity(
        lowstate_serial_path=files["identity"],
        salt_path=files["salt"],
        identity_required_samples=3,
        identity_max_age_s=1.0,
    )["robot"]["identity"].startswith("sha256:")


def test_atomic_write_is_canonical_private_and_has_no_temporary_file(
    tmp_path: Path,
) -> None:
    payload, _ = _build(tmp_path)
    destination = write_approval_atomic(
        Path("var/approvals/session.json"), payload, repo_root=tmp_path
    )

    assert destination.read_bytes() == _canonical_bytes(payload)
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    assert list(destination.parent.glob("*.tmp")) == []


def test_atomic_write_rejects_outside_var_and_implicit_replace(tmp_path: Path) -> None:
    payload, _ = _build(tmp_path)
    with pytest.raises(ApprovalError, match="below"):
        write_approval_atomic(tmp_path / "approval.json", payload, repo_root=tmp_path)

    destination = write_approval_atomic(
        Path("var/approval.json"), payload, repo_root=tmp_path
    )
    with pytest.raises(ApprovalError, match="already exists"):
        write_approval_atomic(destination, payload, repo_root=tmp_path)


def test_verify_is_read_only_for_content_mode_and_mtime(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    approval = _write_payload(tmp_path, payload)
    before = (
        approval.read_bytes(),
        approval.stat().st_mode,
        approval.stat().st_mtime_ns,
    )

    verify_approval_file(
        approval,
        allowlist_path=allowlist,
        expected_command_set=SUPPORTED_COMMAND_SET,
        expected_api_ids=SUPPORTED_API_IDS,
        expected_profiles=PROFILES,
        now=NOW,
        repo_root=tmp_path,
    )

    after = (
        approval.read_bytes(),
        approval.stat().st_mode,
        approval.stat().st_mtime_ns,
    )
    assert after == before


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("command_set", "go2_other", "command_set"),
        ("api_ids", {"StopMove": 1003, "Move": 9999}, "api_ids"),
        ("profiles", ["mapped_lab"], "profiles"),
        ("approved", False, "schema/status"),
        ("consumer_contract", "other", "consumer_contract"),
    ],
)
def test_verify_rejects_contract_drift(
    tmp_path: Path, field: str, value: object, message: str
) -> None:
    payload, allowlist = _build(tmp_path)
    payload[field] = value

    with pytest.raises(ApprovalError, match=message):
        _verify(tmp_path, payload, allowlist)


def test_verify_rejects_allowlist_byte_drift(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    allowlist.write_text(
        allowlist.read_text(encoding="utf-8") + "# drift\n", encoding="utf-8"
    )

    with pytest.raises(ApprovalError, match="allowlist SHA-256 drifted"):
        _verify(tmp_path, payload, allowlist)


def test_verify_rejects_allowlist_id_and_api_drift(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    changed = _allowlist_payload()
    changed["command_set"]["api_ids"]["Move"] = 9999
    allowlist.write_text(yaml.safe_dump(changed, sort_keys=False), encoding="utf-8")
    payload["allowlist_sha256"] = (
        __import__("hashlib").sha256(allowlist.read_bytes()).hexdigest()
    )

    with pytest.raises(ApprovalError, match="api id drifted for Move"):
        _verify(tmp_path, payload, allowlist)


def test_verify_rejects_evidence_content_drift(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    evidence = tmp_path / payload["evidence"]["Move"]["path"]
    evidence.write_bytes(b"changed")
    evidence.chmod(0o600)

    with pytest.raises(ApprovalError, match="Move content drifted"):
        _verify(tmp_path, payload, allowlist)


@pytest.mark.parametrize(
    ("approved_at", "expires_at", "message"),
    [
        ("2026-07-14T10:31:00Z", "2026-07-14T11:31:00Z", "future"),
        ("2026-07-14T09:00:00Z", "2026-07-14T10:30:00Z", "expired"),
        ("2026-07-14T00:00:00Z", "2026-07-14T11:00:00Z", "validity window"),
    ],
)
def test_verify_rejects_future_expired_or_overlong_window(
    tmp_path: Path, approved_at: str, expires_at: str, message: str
) -> None:
    payload, allowlist = _build(tmp_path)
    payload["approved_at"] = approved_at
    payload["expires_at"] = expires_at

    with pytest.raises(ApprovalError, match=message):
        _verify(tmp_path, payload, allowlist)


def test_verify_rejects_non_integral_minute_validity_metadata(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    payload["expires_at"] = "2026-07-14T11:30:30Z"

    with pytest.raises(ApprovalError, match="validity metadata"):
        _verify(tmp_path, payload, allowlist)


def test_build_rejects_future_or_stale_evidence(tmp_path: Path) -> None:
    with pytest.raises(ApprovalError, match="future"):
        _build(tmp_path, move_confirmed_at=NOW + timedelta(seconds=6))
    with pytest.raises(ApprovalError, match="older than 24 hours"):
        _build(tmp_path, stopmove_confirmed_at=NOW - timedelta(hours=24, seconds=1))


def test_build_rejects_naive_timestamps_and_invalid_validity(tmp_path: Path) -> None:
    with pytest.raises(ApprovalError, match="timezone"):
        _build(tmp_path, now=datetime(2026, 7, 14, 10, 30, 0))
    with pytest.raises(ApprovalError, match="timezone"):
        _build(
            tmp_path,
            stopmove_confirmed_at=datetime(2026, 7, 14, 10, 28, 0),
        )
    with pytest.raises(ApprovalError, match="1..480"):
        _build(tmp_path, valid_for_minutes=MAX_VALIDITY_MINUTES + 1)


@pytest.mark.parametrize(
    "profiles",
    [
        ["micro_lab", "micro_lab"],
        ["unknown_lab"],
        ["safe_lab"],
    ],
)
def test_build_rejects_duplicate_unknown_or_non_actuating_profiles(
    tmp_path: Path, profiles: list[str]
) -> None:
    with pytest.raises(ApprovalError, match="profiles|closed set"):
        _build(tmp_path, profiles=profiles)


def test_build_rejects_empty_evidence(tmp_path: Path) -> None:
    empty = _private_file(tmp_path / "var/evidence/empty.json", b"")

    with pytest.raises(ApprovalError, match="must not be empty"):
        _build(tmp_path, move_evidence_path=empty)


def test_verify_rejects_unknown_fields_noncanonical_json_and_public_mode(
    tmp_path: Path,
) -> None:
    payload, allowlist = _build(tmp_path)
    payload["unexpected"] = True
    with pytest.raises(ApprovalError, match=r"unknown=\['unexpected'\]"):
        _verify(tmp_path, payload, allowlist)

    payload.pop("unexpected")
    approval = tmp_path / "var/approvals/noncanonical.json"
    approval.parent.mkdir(parents=True, exist_ok=True)
    approval.write_text(json.dumps(payload, indent=2), encoding="ascii")
    approval.chmod(0o600)
    with pytest.raises(ApprovalError, match="not canonical"):
        verify_approval_file(
            approval,
            allowlist_path=allowlist,
            expected_command_set=SUPPORTED_COMMAND_SET,
            expected_api_ids=SUPPORTED_API_IDS,
            expected_profiles=PROFILES,
            now=NOW,
            repo_root=tmp_path,
        )

    approval.write_bytes(_canonical_bytes(payload))
    approval.chmod(0o644)
    with pytest.raises(ApprovalError, match="0400 or 0600"):
        verify_approval_file(
            approval,
            allowlist_path=allowlist,
            expected_command_set=SUPPORTED_COMMAND_SET,
            expected_api_ids=SUPPORTED_API_IDS,
            expected_profiles=PROFILES,
            now=NOW,
            repo_root=tmp_path,
        )


def test_verify_rejects_symlinked_approval(tmp_path: Path) -> None:
    payload, allowlist = _build(tmp_path)
    target = _write_payload(tmp_path, payload, "target.json")
    symlink = target.with_name("symlink.json")
    symlink.symlink_to(target)

    with pytest.raises(ApprovalError, match="must not be a symlink"):
        verify_approval_file(
            symlink,
            allowlist_path=allowlist,
            expected_command_set=SUPPORTED_COMMAND_SET,
            expected_api_ids=SUPPORTED_API_IDS,
            expected_profiles=PROFILES,
            now=NOW,
            repo_root=tmp_path,
        )


def test_generate_parser_requires_all_three_exact_human_confirmations() -> None:
    parser = build_parser()
    generate = parser._subparsers._group_actions[0].choices["generate"]
    help_text = generate.format_help()
    actions = {action.dest: action for action in generate._actions}

    assert HUMAN_CONFIRMATION in help_text
    assert STOPMOVE_CONFIRMATION in help_text
    assert MOVE_CONFIRMATION in help_text
    assert "--confirm-human" in help_text
    assert "--confirm-stopmove" in help_text
    assert "--confirm-bounded-move" in help_text
    assert actions["confirm_human"].required is True
    assert actions["confirm_human"].choices == (HUMAN_CONFIRMATION,)
    assert actions["confirm_stopmove"].required is True
    assert actions["confirm_stopmove"].choices == (STOPMOVE_CONFIRMATION,)
    assert actions["confirm_bounded_move"].required is True
    assert actions["confirm_bounded_move"].choices == (MOVE_CONFIRMATION,)
    assert actions["lowstate_serial_file"].required is True
    assert actions["identity_salt_file"].required is True
    assert actions["identity_required_samples"].required is True
    assert actions["identity_max_age_s"].required is True

    prepare = parser._subparsers._group_actions[0].choices["prepare-identity"]
    prepare_actions = {action.dest: action for action in prepare._actions}
    assert prepare_actions["lowstate_serial_file"].required is True
    assert prepare_actions["identity_salt_file"].required is True


def test_verify_requires_and_enforces_the_active_profile(tmp_path: Path) -> None:
    parser = build_parser()
    verify = parser._subparsers._group_actions[0].choices["verify"]
    actions = {action.dest: action for action in verify._actions}
    assert actions["active_profile"].required is True

    payload, allowlist = _build(tmp_path)
    approval = _write_payload(tmp_path, payload)
    with pytest.raises(ApprovalError, match="active profile"):
        verify_approval_file(
            approval,
            allowlist_path=allowlist,
            expected_command_set=SUPPORTED_COMMAND_SET,
            expected_api_ids=SUPPORTED_API_IDS,
            expected_profiles=PROFILES,
            required_profile="full_lab",
            now=NOW,
            repo_root=tmp_path,
        )


def test_consumer_projection_carries_the_lowstate_identity_seal(
    tmp_path: Path,
) -> None:
    payload, allowlist = _build(tmp_path)
    projection = _verify(tmp_path, payload, allowlist)

    assert projection["robot"] == {
        "model": "Go2",
        "identity": payload["robot"]["identity"],
        "firmware": "1.1.7-release",
        "identity_version": "lowstate-u32",
    }
    assert projection["identity_observation"] == {
        "required_samples": 3,
        "max_age_s": 1.0,
    }


def test_tool_has_no_ros_or_motion_transport_imports() -> None:
    source = (REPO_ROOT / "tools/go2_command_set_approval.py").read_text(
        encoding="utf-8"
    )

    assert "import rclpy" not in source
    assert "unitree_sdk" not in source
    assert "SportClient" not in source
    assert "publisher.publish" not in source

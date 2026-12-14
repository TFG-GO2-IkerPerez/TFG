from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "go2_lab_session_bundle.py"
SPEC = importlib.util.spec_from_file_location("go2_lab_session_bundle", SCRIPT)
assert SPEC and SPEC.loader
BUNDLE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = BUNDLE
SPEC.loader.exec_module(BUNDLE)
REAL_RESOLVE_YOLO_OBSERVER_ARTIFACTS = BUNDLE.resolve_yolo_observer_artifacts


@pytest.fixture(autouse=True)
def _prepared_yolo_observer(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(weights: Path, report: Path) -> dict[str, object]:
        return {
            "ready": True,
            "weights": str(weights.expanduser().resolve()),
            "report": str(report.expanduser().resolve()),
            "weights_sha256": "weights-sha256",
            "report_sha256": "report-sha256",
            "authority": "observation_only",
            "movement_authority": "none",
            "reason": "test observer ready",
        }

    monkeypatch.setattr(BUNDLE, "resolve_yolo_observer_artifacts", resolve)


def _manifest(root: Path, session: str) -> dict[str, object]:
    return json.loads((root / session / "manifest.json").read_text(encoding="utf-8"))


def test_creates_private_bundle_without_executing_preflight(
    tmp_path: Path, monkeypatch
) -> None:
    called = False

    def fail_if_called(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("preflight must not run by default")

    monkeypatch.setattr(BUNDLE, "execute_preflight", fail_if_called)

    assert BUNDLE.main(["--root", str(tmp_path), "--session", "go2-safe-001"]) == 0
    assert not called

    session_dir = tmp_path / "go2-safe-001"
    assert all((session_dir / name).is_dir() for name in BUNDLE.DIRECTORIES)
    payload = _manifest(tmp_path, "go2-safe-001")
    assert payload["schema"] == BUNDLE.SCHEMA
    assert payload["activation_effect"] == "none"
    assert payload["execution"] == {"preflight": {"state": "not_requested"}}
    assert payload["safety"]["real_arm"] == "disabled"
    assert payload["safety"]["orbital_camera"] == "primary_rgbd_observation"
    assert payload["safety"]["front_camera"] == "auxiliary_2d_diagnostic_only"
    assert payload["perception_observer"]["ready"] is True
    assert payload["perception_observer"]["movement_authority"] == "none"
    assert (session_dir / "metadata" / "git-commit.txt").is_file()


def test_plan_lists_existing_read_only_tools_without_running_them(
    tmp_path: Path, capsys
) -> None:
    assert (
        BUNDLE.main(
            [
                "--root",
                str(tmp_path),
                "--session",
                "go2-plan-001",
                "--interface",
                "enp2s0",
                "--domain",
                "7",
                "--plan",
            ]
        )
        == 0
    )

    output = capsys.readouterr().out
    assert "go2_lab_micro_demo_preflight.py" in output
    assert "record_go2_lab_observability.sh" in output
    assert "capture_yolo26_lab_dataset.sh" in output
    assert "capture_ros_image_evidence.py" in output
    payload = _manifest(tmp_path, "go2-plan-001")
    steps = {step["id"]: step for step in payload["planned_steps"]}
    assert steps["verify_wired_interface"]["command"] == ["ip", "-br", "link"]
    assert steps["preflight_read_only"]["command"][1] == "--live-read-only"
    assert "--require-yolo-observation-ready" in steps["preflight_read_only"]["command"]
    assert "--observation-weights" in steps["preflight_read_only"]["command"]
    assert "--observation-report" in steps["preflight_read_only"]["command"]
    assert "--observation-report-sha256" in steps["preflight_read_only"]["command"]
    assert steps["capture_orbital_d455"]["command"][2] == "/tfg/orbital/color/image_raw"
    assert (
        steps["capture_front_diagnostic"]["command"][3] == "/go2/front_camera/image_raw"
    )
    assert steps["capture_front_diagnostic"]["optional"] is True
    assert (
        "header.frame_id no vacio"
        in steps["capture_front_diagnostic"]["prerequisites"][1]
    )
    assert steps["voice_read_only"]["movement_authority"] == "none"
    assert (
        "perfil YOLOE observation-only" in steps["voice_read_only"]["prerequisites"][1]
    )
    assert (
        "gate report HARDWARE_SAFE_LAB" in steps["voice_read_only"]["prerequisites"][2]
    )
    assert "source_unitree_go2_env.sh" in steps["prepare_read_only_ros_shell"]["shell"]
    assert (
        "render_cyclonedds_config.py" in steps["prepare_read_only_ros_shell"]["shell"]
    )
    calibration = steps["calibrate_orbital_map_dry_run"]
    assert "prepare_orbital_map_calibration.py" in calibration["shell"]
    assert "--dry-run" in calibration["command"]
    assert calibration["movement_authority"] == "none"
    assert calibration["acceptance_requires_separate_command"] is True
    assert "go2_front_camera_bridge.sh" not in output


def test_resume_preserves_existing_evidence_and_rejects_unclaimed_overwrite(
    tmp_path: Path,
) -> None:
    arguments = ["--root", str(tmp_path), "--session", "go2-resume-001"]
    assert BUNDLE.main(arguments) == 0
    sentinel = tmp_path / "go2-resume-001" / "logs" / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    assert BUNDLE.main(arguments) == 2
    assert sentinel.read_text(encoding="utf-8") == "keep"

    assert BUNDLE.main([*arguments, "--resume", "--domain", "9"]) == 0
    payload = _manifest(tmp_path, "go2-resume-001")
    assert payload["revision"] == 2
    assert payload["resumed"] is True
    assert payload["context"]["ros_domain_id"] == 9
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_explicit_run_preflight_is_the_only_executable_path(
    tmp_path: Path, monkeypatch
) -> None:
    calls: list[tuple[list[str], Path]] = []

    def fake_preflight(command: list[str], log_path: Path) -> dict[str, object]:
        calls.append((command, log_path))
        log_path.write_text("read-only", encoding="utf-8")
        return {
            "state": "PASS",
            "returncode": 0,
            "command": command,
            "log": str(log_path),
            "activation_effect": "none",
        }

    monkeypatch.setattr(BUNDLE, "execute_preflight", fake_preflight)
    assert (
        BUNDLE.main(
            [
                "--root",
                str(tmp_path),
                "--session",
                "go2-run-001",
                "--interface",
                "enp2s0",
                "--run-preflight",
            ]
        )
        == 0
    )
    assert len(calls) == 1
    command, _log = calls[0]
    assert command[1:] == [
        "--live-read-only",
        "--interface",
        "enp2s0",
        "--domain",
        "0",
        "--session",
        "observation-001",
        "--evidence-root",
        str(tmp_path / "go2-run-001" / "preflight"),
        "--require-observation-ready",
        "--require-yolo-observation-ready",
        "--observation-weights",
        str(BUNDLE.DEFAULT_YOLOE_WEIGHTS.resolve()),
        "--observation-report",
        str(BUNDLE.DEFAULT_YOLOE_REPORT.resolve()),
        "--observation-report-sha256",
        "report-sha256",
    ]
    payload = _manifest(tmp_path, "go2-run-001")
    assert payload["execution"]["preflight"]["state"] == "PASS"


def test_unique_active_wired_interface_is_detected_without_environment(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        BUNDLE,
        "wired_interface_candidates",
        lambda: [{"name": "enxgo2", "carrier": True, "operstate": "up"}],
    )
    selection = BUNDLE.resolve_interface("", environment={})
    assert selection["selected"] == "enxgo2"
    assert selection["source"] == "auto_detected"


def test_stale_environment_does_not_override_unique_active_interface(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        BUNDLE,
        "wired_interface_candidates",
        lambda: [
            {"name": "eno1", "carrier": False, "operstate": "down"},
            {"name": "enxgo2", "carrier": True, "operstate": "up"},
        ],
    )
    selection = BUNDLE.resolve_interface("", environment={"TFG_GO2_INTERFACE": "eno1"})
    assert selection["selected"] == "enxgo2"
    assert selection["source"] == "auto_detected"


def test_ambiguous_active_interfaces_block_live_preflight_without_running(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        BUNDLE,
        "wired_interface_candidates",
        lambda: [
            {"name": "eno1", "carrier": True, "operstate": "up"},
            {"name": "enxgo2", "carrier": True, "operstate": "up"},
        ],
    )
    called = False

    def fail_if_called(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("ambiguous interface must not run preflight")

    monkeypatch.setattr(BUNDLE, "execute_preflight", fail_if_called)
    assert (
        BUNDLE.main(
            [
                "--root",
                str(tmp_path),
                "--session",
                "go2-ambiguous-001",
                "--run-preflight",
            ]
        )
        == 2
    )
    assert not called


def test_auto_detected_interface_is_only_a_suggestion_until_cli_confirms_it(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        BUNDLE,
        "wired_interface_candidates",
        lambda: [{"name": "enxgo2", "carrier": True, "operstate": "up"}],
    )
    called = False

    def fail_if_called(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError(
            "detected link must not be used without explicit confirmation"
        )

    monkeypatch.setattr(BUNDLE, "execute_preflight", fail_if_called)
    assert (
        BUNDLE.main(
            ["--root", str(tmp_path), "--session", "go2-auto-001", "--run-preflight"]
        )
        == 2
    )
    assert not called


def test_missing_yolo_observer_blocks_live_preflight_before_bundle_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        BUNDLE,
        "resolve_yolo_observer_artifacts",
        REAL_RESOLVE_YOLO_OBSERVER_ARTIFACTS,
    )
    root = tmp_path / "evidence"
    arguments = [
        "--root",
        str(root),
        "--session",
        "go2-yolo-missing-001",
        "--interface",
        "enp2s0",
        "--yolo-weights",
        str(tmp_path / "missing.pt"),
        "--yolo-report",
        str(tmp_path / "missing.json"),
    ]

    assert BUNDLE.main([*arguments, "--run-preflight"]) == 2
    assert not (root / "go2-yolo-missing-001").exists()

    assert BUNDLE.main([*arguments, "--plan"]) == 0
    payload = _manifest(root, "go2-yolo-missing-001")
    steps = {step["id"]: step for step in payload["planned_steps"]}
    assert payload["perception_observer"]["ready"] is False
    assert steps["preflight_read_only"]["runnable"] is False
    assert steps["preflight_read_only"]["requires_yolo_observer"] is True


def test_resolve_yolo_observer_artifacts_binds_exact_files(tmp_path: Path) -> None:
    weights = tmp_path / "observer.pt"
    report = tmp_path / "observer.json"
    weights.write_bytes(b"prepared-yolo-observer")
    weights_hash = BUNDLE.sha256(weights)
    report.write_text(
        json.dumps(
            {
                "schema": BUNDLE.YOLOE_REPORT_SCHEMA,
                "ok": True,
                "runtime_valid": True,
                "quality_accepted": True,
                "prepared_model": {
                    "weights": {
                        "sha256": weights_hash,
                        "bytes": weights.stat().st_size,
                    }
                },
                "quality": {
                    "quality_accepted": True,
                    "authority": "observation_only",
                    "movement_authority": "none",
                },
            }
        ),
        encoding="utf-8",
    )

    result = REAL_RESOLVE_YOLO_OBSERVER_ARTIFACTS(weights, report)

    assert result["ready"] is True
    assert result["weights_sha256"] == weights_hash
    assert result["report_sha256"] == BUNDLE.sha256(report)
    assert result["movement_authority"] == "none"


def test_unresolved_plan_never_prints_a_placeholder_interface(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(BUNDLE, "wired_interface_candidates", lambda: [])
    assert (
        BUNDLE.main(
            ["--root", str(tmp_path), "--session", "go2-unresolved-001", "--plan"]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "<GO2_ETHERNET_INTERFACE>" not in output
    assert "[BLOCKED]" in output
    payload = _manifest(tmp_path, "go2-unresolved-001")
    assert payload["context"]["interface"] is None
    steps = {step["id"]: step for step in payload["planned_steps"]}
    assert steps["preflight_read_only"]["command"] is None
    assert steps["preflight_read_only"]["runnable"] is False


def test_plan_and_preflight_are_mutually_exclusive_and_source_has_no_actuation() -> (
    None
):
    assert (
        BUNDLE.main(["--session", "go2-invalid-001", "--plan", "--run-preflight"]) == 2
    )
    source = SCRIPT.read_text(encoding="utf-8")
    assert "ros2 topic pub" not in source
    assert "run_go2_command_bridge.sh" not in source
    assert "go2_front_camera_bridge.sh" not in source
    assert "--configure" not in source
    assert "--open-ufw" not in source

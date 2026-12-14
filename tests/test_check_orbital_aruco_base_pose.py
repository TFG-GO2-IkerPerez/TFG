from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from tools import check_orbital_aruco_base_pose as preflight
from tools.check_orbital_aruco_base_pose import (
    REPO_ROOT,
    check_tf,
    parse_json_payload,
    validate_health_payload,
)


TOOL = REPO_ROOT / "tools" / "check_orbital_aruco_base_pose.py"


def _panel_payload() -> dict[str, object]:
    return {
        "schema": "tfg.perception.orbital_aruco_panel.v1",
        "enabled": True,
        "map_frame": "map",
        "camera_frame": "orbital_color_optical_frame",
        "base_frame": "go2_orbital_base",
        "markers": [
            {
                "id": 41,
                "marker_size_m": 0.08,
                "marker_T_base": {
                    "translation_m": [0.0, 0.0, 0.0],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
            {
                "id": 42,
                "marker_size_m": 0.08,
                "marker_T_base": {
                    "translation_m": [0.08, 0.0, 0.0],
                    "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
            },
        ],
    }


def test_dry_run_validates_measured_panel_without_ros(tmp_path: Path) -> None:
    config = tmp_path / "panel.json"
    evidence_dir = tmp_path / "evidence"
    config.write_text(json.dumps(_panel_payload()), encoding="utf-8")

    result = subprocess.run(
        [
            str(TOOL),
            "--dry-run",
            "--config",
            str(config),
            "--evidence-dir",
            str(evidence_dir),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    report = json.loads((evidence_dir / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["movement_authority"] == "none"
    assert report["checks"] == {"health": "SKIPPED", "panel": "PASS", "tf": "SKIPPED"}


def test_health_parser_accepts_plain_and_quoted_ros_string_payloads() -> None:
    payload = {
        "schema": "tfg.perception.orbital_base_pose_health.v1",
        "candidate_base_frame": "go2_orbital_base",
        "motion_authority": "none",
        "available": True,
        "fresh": True,
    }
    raw = json.dumps(payload)

    assert parse_json_payload(raw) == payload
    assert parse_json_payload(json.dumps(raw)) == payload
    assert (
        validate_health_payload(
            raw,
            expected_base_frame="go2_orbital_base",
            max_age_s=0.75,
        )
        == payload
    )


def test_health_parser_rejects_an_actuating_or_wrong_candidate() -> None:
    payload = {
        "schema": "tfg.perception.orbital_base_pose_health.v1",
        "candidate_base_frame": "base_link",
        "motion_authority": "none",
        "available": True,
        "fresh": True,
    }

    with pytest.raises(ValueError, match="otro frame"):
        validate_health_payload(
            json.dumps(payload),
            expected_base_frame="go2_orbital_base",
            max_age_s=0.75,
        )


def test_tf_probe_accepts_evidence_printed_before_its_expected_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def timed_out_probe(
        *_args: object, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(
            ["ros2", "run", "tf2_ros", "tf2_echo"],
            3.0,
            output="Translation: [1.0, 2.0, 0.0]\nRotation: in Quaternion",
        )

    monkeypatch.setattr(preflight, "run_read_only", timed_out_probe)

    available, output, reason = check_tf(
        map_frame="map",
        base_frame="go2_orbital_base",
        timeout_s=3.0,
    )

    assert available is True
    assert "Translation:" in output
    assert reason == "fresh candidate TF observed"


def test_bounded_read_only_probe_terminates_its_process_group() -> None:
    with pytest.raises(subprocess.TimeoutExpired) as raised:
        preflight.run_read_only(
            [
                sys.executable,
                "-c",
                "import time; print('partial evidence', flush=True); time.sleep(30)",
            ],
            timeout_s=0.1,
        )

    assert "partial evidence" in str(raised.value.stdout)


def test_source_remains_observation_only() -> None:
    source = TOOL.read_text(encoding="utf-8")

    assert "ros2 topic pub" not in source
    assert "cmd_vel" not in source
    assert "go2_command_bridge" not in source
    assert "ActionClient(" not in source
    assert "start_new_session=True" in source

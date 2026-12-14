from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from argparse import Namespace
from datetime import datetime, timezone
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "go2_lab_micro_demo_preflight.py"
SPEC = importlib.util.spec_from_file_location("go2_micro_preflight", SCRIPT)
assert SPEC and SPEC.loader
PREFLIGHT = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PREFLIGHT
SPEC.loader.exec_module(PREFLIGHT)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _calibration_payload() -> dict[str, object]:
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return {
        "schema": "tfg.perception.orbital_camera_calibration.v1",
        "enabled": True,
        "camera": {
            "alias": "primary_orbital_camera",
            "frame_id": "orbital_color_optical_frame",
        },
        "image": {"width": 1280, "height": 720, "intrinsics_sha256": "a" * 64},
        "map": {
            "frame_id": "map",
            "revision": "lab-map-readonly-v1",
            "map_T_camera": {
                "translation_m": [2.0, -1.0, 2.5],
                "rotation_xyzw": [0.0, 0.0, 0.0, 1.0],
            },
        },
        "validation": {
            "calibrated_at": now,
            "reprojection_rmse_px": 0.7,
            "position_rmse_m": 0.04,
            "valid_polygon_px": [[20, 20], [1260, 20], [1260, 700], [20, 700]],
            "depth_range_m": {"min": 0.5, "max": 8.0},
        },
    }


def _write_calibration(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    path = tmp_path / "orbital-calibration.json"
    payload = _calibration_payload()
    path.write_text(json.dumps(payload), encoding="utf-8")
    calibration_time = payload["validation"]["calibrated_at"]  # type: ignore[index]
    return path, {
        "TFG_PRIMARY_CAMERA_CALIBRATION_VALIDATED": "1",
        "TFG_PRIMARY_CAMERA_CALIBRATION_PATH": str(path),
        "TFG_PRIMARY_CAMERA_CALIBRATION_SHA256": _sha256(path),
        "TFG_PRIMARY_CAMERA_CALIBRATION_CAPTURED_AT": str(calibration_time),
        "TFG_PRIMARY_CAMERA_CALIBRATION_MAX_AGE_SECONDS": "3600",
    }


def _write_deployment_bundle(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    weights = tmp_path / "yolo26_lab.pt"
    weights.write_bytes(b"accepted-pytorch-weights")
    digest = _sha256(weights)
    source = {
        "hash_algorithm": "sha256",
        "weights_sha256": digest,
        "config_sha256": "b" * 64,
        "dataset_yaml_sha256": "c" * 64,
        "dataset_manifest_sha256": "d" * 64,
        "dataset_sha256": "e" * 64,
        "evaluation_report_sha256": "f" * 64,
        "acceptance_report_sha256": "0" * 64,
    }
    manifest = tmp_path / "deployment_manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.deployment-manifest.v1",
                "accepted": True,
                "classes": list(PREFLIGHT.CANONICAL_YOLO_CLASSES),
                "source": source,
                "artifacts": {
                    "pytorch": {
                        "format": "pytorch",
                        "filename": weights.name,
                        "sha256": digest,
                        "bytes": weights.stat().st_size,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return (
        manifest,
        weights,
        {
            "TFG_GO2_PERCEPTION_MANIFEST_PATH": str(manifest),
            "TFG_GO2_PERCEPTION_MANIFEST_SHA256": _sha256(manifest),
            "TFG_GO2_PERCEPTION_WEIGHTS": str(weights),
        },
    )


def _write_yoloe_observation_report(
    tmp_path: Path,
) -> tuple[Path, Path, dict[str, str]]:
    weights = tmp_path / "yoloe-lab.pt"
    weights.write_bytes(b"quality-accepted-yoloe-observer")
    weights_hash = _sha256(weights)
    labels = [
        "person",
        "green bottle",
        "orange ball",
        "blue ball",
        "green ball",
        "cup",
        "backpack",
        "chair",
        "box",
        "red button",
        "cone",
    ]
    model = {
        "model_type": "YOLOE",
        "labels": labels,
        "weights": {
            "path": str(weights),
            "bytes": weights.stat().st_size,
            "sha256": weights_hash,
        },
    }
    report = tmp_path / "yoloe-quality.json"
    report.write_text(
        json.dumps(
            {
                "schema": "tfg.perception.yoloe-lab-profile-report.v1",
                "ok": True,
                "runtime_valid": True,
                "quality_accepted": True,
                "prepared_model": model,
                "clean_process_reload": {
                    "schema": "tfg.perception.yoloe-lab-profile-report.v1",
                    "ok": True,
                    "runtime_valid": True,
                    "quality_accepted": False,
                    "clean_process": True,
                    "model": model,
                },
                "image_audit": {
                    "image_count": 7,
                    "runs_per_image": 3,
                    "fps": 31.5,
                },
                "quality": {
                    "evaluated": True,
                    "quality_accepted": True,
                    "authority": "observation_only",
                    "movement_authority": "none",
                    "gates": {
                        "presence_recall": True,
                        "per_class_recall": True,
                        "required_class_coverage": True,
                        "false_positive_presence": True,
                        "false_positive_rate": True,
                        "forbidden_presence": True,
                    },
                    "rejection_reasons": [],
                },
            }
        ),
        encoding="utf-8",
    )
    return (
        report,
        weights,
        {
            "TFG_GO2_PERCEPTION_WEIGHTS": str(weights),
            "TFG_GO2_PERCEPTION_OBSERVATION_REPORT": str(report),
            "TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256": _sha256(report),
        },
    )


def test_dry_run_is_non_actuating_and_blocks_motion_phases(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--session",
            "fixture-demo",
            "--evidence-root",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "fixture-demo" / "preflight.json").read_text())
    assert report["activation_effect"] == "none"
    assert report["mode"] == "dry_run"
    assert report["phase_verdicts"]["observation"]["state"] == "PENDING"
    assert report["phase_verdicts"]["relative_micro_movement"]["state"] == "BLOCKED"
    assert report["phase_verdicts"]["object_navigation"]["state"] == "BLOCKED"
    assert report["phase_verdicts"]["yolo_observation"]["state"] == "BLOCKED"
    assert report["real_arm"] == "disabled"
    assert report["ros_domain_id"] == 0
    assert report["domains"] == {
        "robot_graph": {
            "ros_domain_id": 0,
            "interface": None,
            "local_only": False,
        },
        "orbital_perception": {
            "ros_domain_id": 231,
            "interface": "loopback",
            "local_only": True,
        },
    }


def test_preflight_source_has_no_motion_publisher_or_bridge_launch() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert "ros2 topic pub" not in source
    assert "--armed" not in source
    assert "go2_lab_day.sh" not in source
    assert source.count("run_go2_command_bridge.sh") == 1
    assert "bridge de comandos activo detectado" in source
    assert 'activation_effect": "none"' in source


def test_static_readiness_timeout_is_diagnostic_and_never_relaxes_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], float]] = []

    def timeout_run(
        command: list[str], *, timeout_seconds: float, **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        calls.append((command, timeout_seconds))
        raise subprocess.TimeoutExpired(
            command, timeout_seconds, output="partial audit\n"
        )

    monkeypatch.setattr(PREFLIGHT, "run", timeout_run)
    result = PREFLIGHT.run_static_readiness(
        Namespace(interface="eno1", domain=0, timeout=6.0), tmp_path
    )

    assert result["state"] == "PENDING"
    assert result["diagnostic"] == "timeout"
    assert result["observation_blocking"] is False
    assert not PREFLIGHT.static_readiness_blocks_observation(result)
    assert (tmp_path / "static_readiness.log").read_text(
        encoding="utf-8"
    ) == "partial audit\n"
    assert len(calls) == 1
    command, timeout_seconds = calls[0]
    assert timeout_seconds == PREFLIGHT.STATIC_READINESS_AUDIT_TIMEOUT_SECONDS
    assert "--configure" not in command
    assert "--open-ufw" not in command
    assert {"--no-preflight", "--no-open-ufw", "--no-ping", "--no-probe"} <= set(
        command
    )
    assert command[command.index("--timeout") + 1] == str(
        PREFLIGHT.STATIC_READINESS_PER_COMMAND_TIMEOUT_SECONDS
    )


def test_static_readiness_non_timeout_failure_remains_observation_blocking() -> None:
    result = PREFLIGHT.check("FAIL", "static readiness invalid")

    assert PREFLIGHT.static_readiness_blocks_observation(result)


def test_disabled_orbital_calibration_fails_closed_even_when_hash_matches(
    tmp_path: Path,
) -> None:
    path, environment = _write_calibration(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["enabled"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    environment["TFG_PRIMARY_CAMERA_CALIBRATION_SHA256"] = _sha256(path)

    result = PREFLIGHT.check_calibration(environment)

    assert result["state"] == "FAIL"
    assert "not explicitly enabled" in result["detail"]


def test_complete_orbital_calibration_requires_schema_hash_timestamp_and_freshness(
    tmp_path: Path,
) -> None:
    _path, environment = _write_calibration(tmp_path)

    result = PREFLIGHT.check_calibration(environment)

    assert result["state"] == "PASS"
    assert result["calibration"]["camera_frame"] == "orbital_color_optical_frame"
    assert (
        result["calibration_sha256"]
        == environment["TFG_PRIMARY_CAMERA_CALIBRATION_SHA256"]
    )


def test_deployment_manifest_requires_accepted_schema_hash_and_bound_artifact(
    tmp_path: Path,
) -> None:
    manifest, weights, environment = _write_deployment_bundle(tmp_path)

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["weights"]["state"] == "PASS"
    assert result["deployment_manifest"]["state"] == "PASS"
    weights.write_bytes(b"tampered")
    failed = PREFLIGHT.check_perception_artifacts(environment)
    assert failed["deployment_manifest"]["state"] == "FAIL"
    assert "hash" in failed["deployment_manifest"]["detail"]
    assert manifest.is_file()


def test_deployment_manifest_without_its_own_hash_fails_closed(tmp_path: Path) -> None:
    _manifest, _weights, environment = _write_deployment_bundle(tmp_path)
    environment.pop("TFG_GO2_PERCEPTION_MANIFEST_SHA256")

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["deployment_manifest"]["state"] == "FAIL"
    assert "MANIFEST_SHA256" in result["deployment_manifest"]["detail"]


def test_missing_declared_deployment_manifest_is_a_reported_failure(
    tmp_path: Path,
) -> None:
    weights = tmp_path / "weights.pt"
    weights.write_bytes(b"candidate")
    environment = {
        "TFG_GO2_PERCEPTION_WEIGHTS": str(weights),
        "TFG_GO2_PERCEPTION_MANIFEST_PATH": str(tmp_path / "missing.json"),
        "TFG_GO2_PERCEPTION_MANIFEST_SHA256": "0" * 64,
    }

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["deployment_manifest"]["state"] == "FAIL"
    assert "no encontrado" in result["deployment_manifest"]["detail"]


def test_yoloe_quality_report_is_bound_to_weights_and_observation_only(
    tmp_path: Path,
) -> None:
    report, weights, environment = _write_yoloe_observation_report(tmp_path)

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["weights"]["state"] == "PASS"
    accepted = result["observation_quality_report"]
    assert accepted["state"] == "PASS"
    assert accepted["authority"] == "observation_only"
    assert accepted["movement_authority"] == "none"
    assert accepted["weights_sha256"] == _sha256(weights)
    weights.write_bytes(b"tampered")
    failed = PREFLIGHT.check_perception_artifacts(environment)
    assert failed["observation_quality_report"]["state"] == "FAIL"
    assert report.is_file()


def test_yoloe_quality_report_requires_its_own_hash(tmp_path: Path) -> None:
    _report, _weights, environment = _write_yoloe_observation_report(tmp_path)
    environment.pop("TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256")

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["observation_quality_report"]["state"] == "FAIL"
    assert "OBSERVATION_REPORT_SHA256" in result["observation_quality_report"]["detail"]


@pytest.mark.parametrize(
    ("mutation", "expected_detail"),
    [
        (("quality", "movement_authority", "navigation"), "observation-only"),
        (("quality", "gates", {"presence_recall": False}), "failed or invalid gate"),
    ],
)
def test_yoloe_quality_report_rejects_authority_or_failed_gates(
    tmp_path: Path,
    mutation: tuple[str, str, object],
    expected_detail: str,
) -> None:
    report, _weights, environment = _write_yoloe_observation_report(tmp_path)
    payload = json.loads(report.read_text(encoding="utf-8"))
    section, field, value = mutation
    payload[section][field] = value
    report.write_text(json.dumps(payload), encoding="utf-8")
    environment["TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256"] = _sha256(report)

    result = PREFLIGHT.check_perception_artifacts(environment)

    assert result["observation_quality_report"]["state"] == "FAIL"
    assert expected_detail in result["observation_quality_report"]["detail"]


def test_require_yolo_observation_ready_is_independent_from_motion(
    tmp_path: Path,
) -> None:
    report_path, weights, environment = _write_yoloe_observation_report(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--require-yolo-observation-ready",
            "--observation-weights",
            str(weights),
            "--observation-report",
            str(report_path),
            "--observation-report-sha256",
            environment["TFG_GO2_PERCEPTION_OBSERVATION_REPORT_SHA256"],
            "--session",
            "yolo-observation-ready",
            "--evidence-root",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(
        (tmp_path / "yolo-observation-ready" / "preflight.json").read_text()
    )
    assert report["phase_verdicts"]["yolo_observation"]["state"] == "PASS"
    assert report["phase_verdicts"]["relative_micro_movement"]["state"] == "BLOCKED"
    assert report["phase_verdicts"]["object_navigation"]["state"] == "BLOCKED"


def test_partial_yoloe_cli_binding_is_rejected_before_writing_evidence(
    tmp_path: Path,
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--observation-weights",
            str(tmp_path / "weights.pt"),
            "--session",
            "partial-yolo-binding",
            "--evidence-root",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 2
    assert "weights, report and report SHA-256" in result.stderr
    assert not (tmp_path / "partial-yolo-binding").exists()


def test_attestations_remain_record_only_and_never_unlock_motion(
    tmp_path: Path,
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--session",
            "attested-demo",
            "--evidence-root",
            str(tmp_path),
            "--attestation-operator",
            "supervisor-a",
            "--attest-physical-stop",
            "--attest-vendor-stop",
            "--attest-safe-area",
            "--attest-supervisor",
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "attested-demo" / "preflight.json").read_text())
    assert (
        report["checks"]["stop_route"]["physical_stop_verified"]["state"] == "ATTESTED"
    )
    assert report["phase_verdicts"]["relative_micro_movement"]["state"] == "BLOCKED"
    assert report["phase_verdicts"]["object_navigation"]["state"] == "BLOCKED"


def test_attestations_require_an_identified_operator(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--session",
            "invalid-attest",
            "--evidence-root",
            str(tmp_path),
            "--attest-safe-area",
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 2
    assert "attestation-operator" in result.stderr


@pytest.mark.parametrize(
    ("output", "expected"),
    [("average rate: 15.000\n", 15.0), ("no samples\n", None)],
)
def test_rate_parser_fails_closed_without_a_measured_cadence(
    output: str, expected: float | None
) -> None:
    assert PREFLIGHT.parse_average_rate(output) == expected


def test_echo_field_parser_ignores_cyclonedds_notice_and_yaml_marker() -> None:
    output = (
        '1785414210.369536 [231] ros2: selected interface "lo"\n'
        "orbital_color_optical_frame\n"
        "---\n"
    )

    assert PREFLIGHT.parse_echo_field(output) == "orbital_color_optical_frame"
    assert PREFLIGHT.parse_echo_field("---\n") is None


def _split_domain_args(**overrides: object) -> Namespace:
    values: dict[str, object] = {
        "interface": "eno1",
        "domain": 0,
        "orbital_domain": 231,
        "timeout": 1.0,
        "cadence_seconds": 2.0,
        "min_camera_hz": 1.0,
        "color_topic": PREFLIGHT.DEFAULT_COLOR_TOPIC,
        "depth_topic": PREFLIGHT.DEFAULT_DEPTH_TOPIC,
        "info_topic": PREFLIGHT.DEFAULT_INFO_TOPIC,
        "front_topic": PREFLIGHT.DEFAULT_FRONT_TOPIC,
        "yolo_annotated_topic": PREFLIGHT.DEFAULT_YOLO_ANNOTATED_TOPIC,
        "yolo_detections_topic": PREFLIGHT.DEFAULT_YOLO_DETECTIONS_TOPIC,
        "yolo_health_topic": PREFLIGHT.DEFAULT_YOLO_HEALTH_TOPIC,
        "tf_timeout": 1.0,
        "max_tf_translation_error_m": 0.03,
        "max_tf_rotation_error_deg": 1.0,
    }
    values.update(overrides)
    return Namespace(**values)


def _install_split_domain_runner(
    monkeypatch: pytest.MonkeyPatch,
    *,
    robot_list_returncode: int = 0,
    orbital_list_returncode: int = 0,
    omitted_orbital_topics: set[str] | None = None,
    cadence_output: str = "average rate: 15.000\n",
) -> list[tuple[list[str], dict[str, str]]]:
    robot_topics = {
        PREFLIGHT.DEFAULT_FRONT_TOPIC,
        "/tf",
        "/tf_static",
        "/map",
    }
    orbital_types = {
        PREFLIGHT.DEFAULT_COLOR_TOPIC: "sensor_msgs/msg/Image",
        PREFLIGHT.DEFAULT_DEPTH_TOPIC: "sensor_msgs/msg/Image",
        PREFLIGHT.DEFAULT_INFO_TOPIC: "sensor_msgs/msg/CameraInfo",
        PREFLIGHT.DEFAULT_YOLO_ANNOTATED_TOPIC: "sensor_msgs/msg/Image",
        PREFLIGHT.DEFAULT_YOLO_DETECTIONS_TOPIC: "std_msgs/msg/String",
        PREFLIGHT.DEFAULT_YOLO_HEALTH_TOPIC: "std_msgs/msg/String",
    }
    for topic in omitted_orbital_topics or set():
        orbital_types.pop(topic, None)
    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        environment = dict(kwargs.get("environment") or {})
        calls.append((command, environment))
        if any(item.endswith("render_cyclonedds_config.py") for item in command):
            return subprocess.CompletedProcess(command, 0, "")
        if command[:3] == ["ros2", "topic", "list"]:
            domain = environment.get("ROS_DOMAIN_ID")
            with_types = "-t" in command
            if domain == "0":
                if robot_list_returncode:
                    return subprocess.CompletedProcess(
                        command, robot_list_returncode, "robot graph unavailable"
                    )
                output = "\n".join(sorted(robot_topics)) + "\n"
                return subprocess.CompletedProcess(command, 0, output)
            if domain == "231":
                if orbital_list_returncode:
                    return subprocess.CompletedProcess(
                        command, orbital_list_returncode, "orbital graph unavailable"
                    )
                if with_types:
                    output = "\n".join(
                        f"{topic} [{message_type}]"
                        for topic, message_type in sorted(orbital_types.items())
                    )
                else:
                    output = "\n".join(sorted(orbital_types))
                return subprocess.CompletedProcess(command, 0, output + "\n")
            raise AssertionError(f"unexpected domain: {domain}")
        if command[:3] == ["ros2", "topic", "info"]:
            topic = command[-1]
            return subprocess.CompletedProcess(
                command, 0, f"Type: {orbital_types[topic]}\n"
            )
        if command[:3] == ["ros2", "topic", "echo"]:
            topic = command[-2]
            value = (
                "orbital_color_optical_frame\n"
                if orbital_types[topic].startswith("sensor_msgs/")
                else '{"ok":true}\n'
            )
            return subprocess.CompletedProcess(command, 0, value)
        if "hz" in command:
            return subprocess.CompletedProcess(command, 124, cadence_output)
        raise AssertionError(command)

    monkeypatch.setattr(PREFLIGHT, "run", fake_run)
    return calls


def test_cli_keeps_domain_alias_and_defaults_orbital_to_local_231() -> None:
    legacy = PREFLIGHT.build_parser().parse_args(["--dry-run", "--domain", "7"])
    explicit = PREFLIGHT.build_parser().parse_args(
        ["--dry-run", "--robot-domain", "8", "--orbital-domain", "230"]
    )

    assert legacy.domain == 7
    assert legacy.orbital_domain == 231
    assert explicit.domain == 8
    assert explicit.orbital_domain == 230


def test_invalid_orbital_domain_is_rejected_before_evidence_is_created(
    tmp_path: Path,
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dry-run",
            "--orbital-domain",
            "233",
            "--session",
            "invalid-orbital-domain",
            "--evidence-root",
            str(tmp_path),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 2
    assert "invalid domain" in result.stderr
    assert not (tmp_path / "invalid-orbital-domain").exists()


def test_split_domains_are_observed_independently_and_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_split_domain_runner(monkeypatch)

    checks = PREFLIGHT.run_topic_observation(
        _split_domain_args(), tmp_path, {"state": "PENDING"}
    )

    assert checks["robot_graph"]["state"] == "PASS"
    assert checks["ros_graph"]["alias_of"] == "robot_graph"
    assert checks["orbital_perception"]["state"] == "PASS"
    assert checks["yolo_diagnostics"]["state"] == "PASS"
    assert checks["yolo_diagnostics"]["movement_authority"] == "none"
    robot_environments = [
        environment
        for command, environment in calls
        if command[:3] == ["ros2", "topic", "list"]
        and environment.get("ROS_DOMAIN_ID") == "0"
    ]
    orbital_environments = [
        environment
        for command, environment in calls
        if command[:3] == ["ros2", "topic", "list"]
        and environment.get("ROS_DOMAIN_ID") == "231"
    ]
    assert robot_environments
    assert all(env.get("TFG_GO2_INTERFACE") == "eno1" for env in robot_environments)
    assert all("CYCLONEDDS_URI" in env for env in robot_environments)
    assert all("ROS_LOCALHOST_ONLY" not in env for env in robot_environments)
    assert orbital_environments
    assert all(env.get("ROS_LOCALHOST_ONLY") == "1" for env in orbital_environments)
    assert all("TFG_GO2_INTERFACE" not in env for env in orbital_environments)
    assert all("CYCLONEDDS_URI" not in env for env in orbital_environments)
    assert all("pub" not in command for command, _environment in calls)


def test_robot_graph_failure_does_not_hide_healthy_orbital_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_split_domain_runner(monkeypatch, robot_list_returncode=2)

    checks = PREFLIGHT.run_topic_observation(
        _split_domain_args(), tmp_path, {"state": "PENDING"}
    )

    assert checks["robot_graph"]["state"] == "FAIL"
    assert checks["orbital_perception"]["state"] == "PASS"
    assert checks["yolo_diagnostics"]["state"] == "PASS"
    assert checks["orbital_rgb"]["state"] == "PASS"


def test_orbital_failure_does_not_relabel_the_robot_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_split_domain_runner(monkeypatch, orbital_list_returncode=2)

    checks = PREFLIGHT.run_topic_observation(
        _split_domain_args(), tmp_path, {"state": "PENDING"}
    )

    assert checks["robot_graph"]["state"] == "PASS"
    assert checks["orbital_perception"]["state"] == "FAIL"
    assert checks["yolo_diagnostics"]["state"] == "FAIL"
    assert checks["go2_front_auxiliary"]["state"] == "PASS"


def test_robot_dds_render_exception_still_allows_orbital_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _install_split_domain_runner(monkeypatch)
    normal_run = PREFLIGHT.run

    def fail_robot_render(
        command: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if any(item.endswith("render_cyclonedds_config.py") for item in command):
            raise subprocess.TimeoutExpired(command, 1.0)
        return normal_run(command, **kwargs)

    monkeypatch.setattr(PREFLIGHT, "run", fail_robot_render)

    checks = PREFLIGHT.run_topic_observation(
        _split_domain_args(), tmp_path, {"state": "PENDING"}
    )

    assert checks["robot_graph"]["state"] == "FAIL"
    assert checks["orbital_perception"]["state"] == "PASS"
    assert checks["yolo_diagnostics"]["state"] == "PASS"
    assert any(
        environment.get("ROS_DOMAIN_ID") == "231" for _command, environment in calls
    )


def test_missing_yolo_diagnostic_fails_yolo_but_not_orbital_rgbd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_split_domain_runner(
        monkeypatch,
        omitted_orbital_topics={PREFLIGHT.DEFAULT_YOLO_HEALTH_TOPIC},
    )

    checks = PREFLIGHT.run_topic_observation(
        _split_domain_args(), tmp_path, {"state": "PENDING"}
    )

    assert checks["orbital_perception"]["state"] == "PASS"
    assert checks["yolo_health"]["state"] == "FAIL"
    assert checks["yolo_diagnostics"]["state"] == "FAIL"
    for key in PREFLIGHT.REQUIRED_YOLO_TOPICS:
        assert checks[key]["movement_authority"] == "none"


def test_live_observation_fails_closed_when_camera_cadence_is_not_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    required_topics = {
        "/tfg/orbital/color/image_raw",
        "/tfg/orbital/aligned_depth_to_color/image_raw",
        "/tfg/orbital/color/camera_info",
    }

    def fake_run(
        command: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if any(item.endswith("render_cyclonedds_config.py") for item in command):
            return subprocess.CompletedProcess(command, 0, "")
        if command[:3] == ["ros2", "topic", "list"] and "-t" in command:
            assert "--no-daemon" in command
            return subprocess.CompletedProcess(command, 0, "")
        if command[:3] == ["ros2", "topic", "list"]:
            assert "--no-daemon" in command
            return subprocess.CompletedProcess(
                command, 0, "\n".join(sorted(required_topics)) + "\n"
            )
        if "info" in command:
            topic = command[-1]
            message_type = (
                "sensor_msgs/msg/CameraInfo"
                if topic.endswith("camera_info")
                else "sensor_msgs/msg/Image"
            )
            return subprocess.CompletedProcess(command, 0, f"Type: {message_type}\n")
        if "echo" in command:
            return subprocess.CompletedProcess(
                command, 0, "orbital_color_optical_frame\n"
            )
        if "hz" in command:
            return subprocess.CompletedProcess(
                command, 124, "no samples before timeout\n"
            )
        raise AssertionError(command)

    monkeypatch.setattr(PREFLIGHT, "run", fake_run)
    args = Namespace(
        interface="eth-go2",
        domain=0,
        timeout=1.0,
        cadence_seconds=2.0,
        min_camera_hz=1.0,
        color_topic="/tfg/orbital/color/image_raw",
        depth_topic="/tfg/orbital/aligned_depth_to_color/image_raw",
        info_topic="/tfg/orbital/color/camera_info",
        front_topic="/go2/front_camera/image_raw",
        tf_timeout=1.0,
        max_tf_translation_error_m=0.03,
        max_tf_rotation_error_deg=1.0,
    )

    checks = PREFLIGHT.run_topic_observation(args, tmp_path, {"state": "PENDING"})

    assert checks["ros_graph"]["state"] == "PASS"
    assert checks["orbital_rgb"]["state"] == "FAIL"
    assert "cadencia insuficiente" in checks["orbital_rgb"]["detail"]


def test_live_observation_returns_complete_fail_closed_result_when_ros_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(
        command: list[str], **_kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if any(item.endswith("render_cyclonedds_config.py") for item in command):
            return subprocess.CompletedProcess(command, 0, "")
        if command[:3] == ["ros2", "topic", "list"]:
            assert "--no-daemon" in command
            return subprocess.CompletedProcess(command, 2, "unsupported graph query")
        raise AssertionError(command)

    monkeypatch.setattr(PREFLIGHT, "run", fake_run)
    args = Namespace(
        interface="eth-go2",
        domain=0,
        timeout=1.0,
    )

    checks = PREFLIGHT.run_topic_observation(args, tmp_path, {"state": "PENDING"})

    assert checks["ros_graph"]["state"] == "FAIL"
    assert checks["orbital_rgb"]["state"] == "FAIL"
    assert checks["orbital_aligned_depth"]["state"] == "FAIL"
    assert checks["orbital_camera_info"]["state"] == "FAIL"
    assert checks["go2_front_auxiliary"]["state"] == "PENDING"

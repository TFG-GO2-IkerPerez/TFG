from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tools.validate_sim_yolo_observer import (
    EXPECTED_GEOMETRY_SOURCE,
    REPORT_SCHEMA,
    SNAPSHOT_SCHEMA,
    ValidationPolicy,
    main,
    validate_snapshot,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config/perception/yolo26_sim_observer_contract.json"


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _contract() -> dict[str, object]:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def _snapshot(*, detections: bool = True, annotated: bool = True) -> dict[str, object]:
    contract = _contract()
    captured = datetime(2026, 7, 29, 12, 0, 2, tzinfo=timezone.utc)
    updated = captured - timedelta(milliseconds=100)
    received = captured - timedelta(milliseconds=50)
    bbox = {"x_min": 10.0, "y_min": 20.0, "x_max": 90.0, "y_max": 130.0}
    items = (
        [
            {
                "object_id": "ball_orange_2d_1",
                "name": "ball_orange_2d_1",
                "label": "ball_orange_2d_1",
                "object_class": "ball",
                "color": "orange",
                "confidence": 0.91,
                "affordances": ["approach", "push"],
                "ambiguous": False,
                "localized": False,
                "validated": False,
                "motion_target_ready": False,
                "risk": "unknown",
                "source": "yolo26_perception_2d",
                "bbox": bbox,
                "spatial_validation": {
                    "source": "yolo26_perception_2d",
                    "modality": "none",
                    "status": "not_localized",
                    "motion_target_ready": False,
                    "reason": "deteccion 2D",
                    "temporal_stability_required": False,
                    "temporal_stable": True,
                },
            }
        ]
        if detections
        else []
    )
    inventory = {
        "schema": "tfg.perception.inventory.v1",
        "topic": "/tfg/perception/detections",
        "scenario": None,
        "mode": "detecting_2d",
        "source": "yolo26_perception_2d",
        "updated_at": updated.isoformat(),
        "available": True,
        "requires_real_perception_replacement": False,
        "detection_count": len(items),
        "detections": items,
        "summary": {
            "classes": {"ball": len(items)} if items else {},
            "colors": {"orange": len(items)} if items else {},
            "ambiguous_count": 0,
            "validated_count": 0,
            "motion_ready_count": 0,
            "localized_count": 0,
        },
    }
    health = {
        "schema": "tfg.perception.health.v1",
        "updated_at": updated.isoformat(),
        "backend": "yoloe26s_lab",
        "profile": "SIMULATION",
        "state": "degraded",
        "motion_target_ready": False,
        "vision_dependent_profile": False,
        "blocks_motion_preparation": False,
        "perception_not_ready": True,
        "reasons": ["calibration missing"],
        "signals": {
            "model_loaded": True,
            "detector_alive": True,
            "last_frame_age_s": 0.05,
            "fps": 7.8,
            "max_confidence": 0.91,
            "calibration_valid": False,
            "tf_valid": False,
            "depth_valid": False,
            "detection_count": len(items),
        },
        "model_identity": {
            "model_profile": "yoloe26s_lab",
            "weights_filename": "yoloe-26s-seg-lab-prompts.pt",
            "weights_sha256": "a" * 64,
            "device": "0",
            "image_size": 640,
        },
        "visualization": {
            "annotated_enabled": True,
            "annotated_topic": "/tfg/perception/yolo_inference/annotated",
            "last_error": None,
        },
        "spatial_sources": {
            "depth": {
                "source_mode": "external_rgbd_map",
                "fresh": False,
                "external_calibration_valid": False,
            },
            "lidar": {
                "enabled": False,
                "calibration_validated": False,
                "fresh": False,
            },
        },
    }
    topics: dict[str, object] = {
        "input_image": {
            "topic": "/tfg/sim/orbital/image_raw",
            "received_at": received.isoformat(),
            "header_stamp_ns": 123_456_789,
            "frame_id": "tfg_orbital_camera_optical_frame",
            "width": 960,
            "height": 720,
            "encoding": "bgr8",
            "step": 2880,
            "data_size": 100,
            "data_sha256": _sha(b"input"),
        },
        "health": {
            "topic": "/tfg/perception/yolo_inference/health",
            "received_at": received.isoformat(),
            "payload": health,
        },
        "inventory": {
            "topic": "/tfg/perception/yolo_inference/detections",
            "received_at": received.isoformat(),
            "payload": inventory,
        },
    }
    if annotated:
        topics["annotated_image"] = {
            "topic": "/tfg/perception/yolo_inference/annotated",
            "received_at": received.isoformat(),
            "header_stamp_ns": 123_456_789,
            "frame_id": "tfg_orbital_camera_optical_frame",
            "width": 960,
            "height": 720,
            "encoding": "bgr8",
            "step": 2880,
            "data_size": 101,
            "data_sha256": _sha(b"annotated"),
        }
    canonical = json.dumps(
        contract, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return {
        "schema": SNAPSHOT_SCHEMA,
        "captured_at": captured.isoformat(),
        "capture_mode": "test",
        "contract_sha256": hashlib.sha256(canonical).hexdigest(),
        "topics": topics,
    }


def _report(
    snapshot: dict[str, object],
    *,
    annotated: str = "required",
    require_detections: bool = True,
) -> dict[str, object]:
    return validate_snapshot(
        snapshot,
        _contract(),
        policy=ValidationPolicy(
            max_age_seconds=1.0,
            annotated=annotated,
            require_detections=require_detections,
        ),
        contract_path=str(CONTRACT_PATH),
    )


def _failure_codes(report: dict[str, object]) -> set[str]:
    return {item["code"] for item in report["failures"]}  # type: ignore[index]


def test_valid_snapshot_proves_rendered_observer_without_motion_authority() -> None:
    report = _report(_snapshot())

    assert report["schema"] == REPORT_SCHEMA
    assert report["ok"] is True
    assert report["camera"]["rendered_gazebo_frames_observed"] is True
    assert report["model_identity"]["weights_sha256"] == "a" * 64
    assert report["authority"] == {
        "observer": "observation_only_2d",
        "observer_movement_authority": "none",
        "geometry_authoritative_source": EXPECTED_GEOMETRY_SOURCE,
        "catalog_geometry_authoritative": True,
        "bbox_to_3d_inference": False,
    }


def test_missing_model_identity_fails_closed() -> None:
    snapshot = _snapshot()
    del snapshot["topics"]["health"]["payload"]["model_identity"]  # type: ignore[index]

    report = _report(snapshot)

    assert report["ok"] is False
    assert "model_identity_present" in _failure_codes(report)


@pytest.mark.parametrize(
    ("field", "value", "expected_code"),
    [
        ("weights_sha256", None, "weights_sha256_present"),
        ("weights_sha256", "ABC", "weights_sha256_present"),
        ("weights_filename", "/private/model.pt", "weights_filename_present"),
        ("image_size", 641, "model_image_size_valid"),
    ],
)
def test_incomplete_model_identity_fails_closed(
    field: str, value: object, expected_code: str
) -> None:
    snapshot = _snapshot()
    snapshot["topics"]["health"]["payload"]["model_identity"][field] = value  # type: ignore[index]

    assert expected_code in _failure_codes(_report(snapshot))


def test_stale_payloads_and_samples_fail_closed() -> None:
    snapshot = _snapshot()
    stale = datetime(2026, 7, 29, 11, 59, 55, tzinfo=timezone.utc).isoformat()
    snapshot["topics"]["health"]["received_at"] = stale  # type: ignore[index]
    snapshot["topics"]["health"]["payload"]["updated_at"] = stale  # type: ignore[index]
    snapshot["topics"]["inventory"]["received_at"] = stale  # type: ignore[index]
    snapshot["topics"]["inventory"]["payload"]["updated_at"] = stale  # type: ignore[index]

    failures = _failure_codes(_report(snapshot))

    assert {
        "health_received_at_fresh",
        "health_updated_at_fresh",
        "inventory_received_at_fresh",
        "inventory_updated_at_fresh",
    }.issubset(failures)


def test_required_annotated_stream_must_exist_and_correlate() -> None:
    missing = _report(_snapshot(annotated=False))
    mismatch_snapshot = _snapshot()
    mismatch_snapshot["topics"]["annotated_image"]["header_stamp_ns"] = 999  # type: ignore[index]
    mismatch = _report(mismatch_snapshot)

    assert "annotated_image_sample_present" in _failure_codes(missing)
    assert "annotated_presence_policy" in _failure_codes(missing)
    assert "annotated_correlates_to_orbital_frame" in _failure_codes(mismatch)


def test_optional_annotated_stream_may_be_absent() -> None:
    report = _report(
        _snapshot(annotated=False),
        annotated="optional",
        require_detections=True,
    )

    assert report["ok"] is True
    assert report["outputs"]["annotated_captured"] is False


def test_empty_inventory_is_configurable() -> None:
    snapshot = _snapshot(detections=False)

    strict = _report(snapshot, require_detections=True)
    permissive = _report(snapshot, require_detections=False)

    assert "detections_presence_policy" in _failure_codes(strict)
    assert permissive["ok"] is True


@pytest.mark.parametrize("field", sorted({"x_m", "distance_m", "approach_goal"}))
def test_any_spatial_field_in_yolo_detection_fails_closed(field: str) -> None:
    snapshot = _snapshot()
    snapshot["topics"]["inventory"]["payload"]["detections"][0][field] = (  # type: ignore[index]
        {"x": 1.0} if field == "approach_goal" else 1.0
    )

    report = _report(snapshot)

    assert "detection_0_no_spatial_fields" in _failure_codes(report)


@pytest.mark.parametrize("field", ("localized", "validated", "motion_target_ready"))
def test_any_spatial_or_motion_claim_fails_closed(field: str) -> None:
    snapshot = _snapshot()
    snapshot["topics"]["inventory"]["payload"]["detections"][0][field] = True  # type: ignore[index]

    assert "detection_0_observation_only" in _failure_codes(_report(snapshot))


def test_health_motion_or_spatial_claim_fails_closed() -> None:
    snapshot = _snapshot()
    health = snapshot["topics"]["health"]["payload"]  # type: ignore[index]
    health["motion_target_ready"] = True
    health["signals"]["depth_valid"] = True

    failures = _failure_codes(_report(snapshot))

    assert "health_motion_authority_none" in failures
    assert "no_spatial_readiness" in failures


def test_contract_with_movement_or_yolo_geometry_authority_is_rejected() -> None:
    snapshot = _snapshot()
    contract = _contract()
    contract["authority"]["movement_authorization"] = "navigation"  # type: ignore[index]
    contract["authority"]["geometry"] = "yolo_bbox"  # type: ignore[index]
    canonical = json.dumps(
        contract, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    snapshot["contract_sha256"] = hashlib.sha256(canonical).hexdigest()

    report = validate_snapshot(
        snapshot,
        contract,
        policy=ValidationPolicy(annotated="required", require_detections=True),
    )

    failures = _failure_codes(report)
    assert "observer_movement_authority_none" in failures
    assert "catalog_geometry_authoritative" in failures


def test_snapshot_contract_hash_binding_is_mandatory() -> None:
    snapshot = _snapshot()
    snapshot["contract_sha256"] = "0" * 64

    assert "contract_hash_bound" in _failure_codes(_report(snapshot))


def test_cli_writes_reproducible_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot_path = tmp_path / "snapshot.json"
    report_path = tmp_path / "report.json"
    snapshot_path.write_text(json.dumps(_snapshot()), encoding="utf-8")

    exit_code = main(
        [
            "--snapshot",
            str(snapshot_path),
            "--contract",
            str(CONTRACT_PATH),
            "--annotated",
            "required",
            "--require-detections",
            "--max-age-seconds",
            "1",
            "--output",
            str(report_path),
        ]
    )

    assert exit_code == 0
    assert "[PASS]" in capsys.readouterr().out
    assert json.loads(report_path.read_text(encoding="utf-8"))["ok"] is True


def test_cli_returns_one_for_rejected_evidence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    snapshot = _snapshot()
    del snapshot["topics"]["health"]["payload"]["model_identity"]  # type: ignore[index]
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")

    exit_code = main(
        [
            "--snapshot",
            str(snapshot_path),
            "--contract",
            str(CONTRACT_PATH),
            "--annotated",
            "required",
            "--require-detections",
        ]
    )

    assert exit_code == 1
    assert "model_identity_present" in capsys.readouterr().err


def test_ros_mode_requires_snapshot_destination() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--ros"])

    assert exc_info.value.code == 2


def test_validation_does_not_mutate_snapshot() -> None:
    snapshot = _snapshot()
    original = deepcopy(snapshot)

    _report(snapshot)

    assert snapshot == original


def test_ros_collector_has_no_publishers_clients_or_action_clients() -> None:
    source = (ROOT / "tools/validate_sim_yolo_observer.py").read_text(encoding="utf-8")

    assert ".create_publisher(" not in source
    assert ".create_client(" not in source
    assert "ActionClient(" not in source


def test_public_wrapper_is_read_only_and_requires_active_simulation() -> None:
    source = (ROOT / "scripts/validate_sim_yolo_observer.sh").read_text(
        encoding="utf-8"
    )

    assert "validate_sim_yolo_observer.py" in source
    assert "--annotated required" in source
    assert "--require-detections" in source
    assert 'TFG_SIM_YOLO_OBSERVER_STATUS:-}" != "ready_2d"' in source
    assert 'ROS_LOCALHOST_ONLY:-}" != "1"' in source
    assert "source_active_simulation_env.sh" in source
    assert "ros2 topic pub" not in source
    assert "run_go2_command_bridge.sh" not in source
    assert "--armed" not in source

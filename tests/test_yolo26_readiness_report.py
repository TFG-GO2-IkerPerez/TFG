from __future__ import annotations

import hashlib
import json
from pathlib import Path

from prepare_yolo26_lab_dataset import CANONICAL_CLASSES
from yolo26_readiness_report import (
    REPORT_SCHEMA,
    build_readiness_report,
    main,
    report_to_markdown,
)


ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts" / "yolo26_readiness_report.sh"


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_core_hash(payload: dict) -> str:
    rendered = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return _sha256_bytes(rendered)


def _frames_hash(frames: list[dict]) -> str:
    digest = hashlib.sha256()
    for frame in sorted(frames, key=lambda item: item["path"]):
        digest.update(frame["path"].encode("utf-8"))
        digest.update(b"\0")
        digest.update(frame["sha256"].encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


def _write_capture(
    root: Path, name: str, classes: list[str], *, consent: bool = False
) -> Path:
    frames = [
        {
            "sequence": 1,
            "path": "images/frame_000001.jpg",
            "size_bytes": 5,
            "sha256": _sha256_bytes(f"{name}-frame".encode("ascii")),
            "source_name": "frame.jpg",
        }
    ]
    payload = {
        "schema": "tfg.yolo26.lab-capture.v1",
        "ok": True,
        "session_id": name,
        "started_at_utc": "2026-06-20T10:00:00Z",
        "completed_at_utc": "2026-06-20T10:00:01Z",
        "source": {"kind": "directory", "path": "/tmp/source"},
        "limits": {"fps": 1.0, "duration_seconds": 1.0, "frame_limit": 1},
        "target_classes": classes,
        "captured_frames": 1,
        "frames": frames,
        "person_consent": {"verified": False, "not_required": True},
        "safety": {
            "ros_motion_access": "none",
            "ros_access": "none",
            "models_downloaded": False,
            "source_modified": False,
        },
        "hashes": {"frames_sha256": _frames_hash(frames)},
    }
    if "person" in classes:
        payload["person_consent"] = (
            {
                "verified": True,
                "consent_schema": "tfg.yolo26.person-consent.v1",
                "consent_sha256": _sha256_bytes(b"consent"),
                "consent_file_name": "person-consent.yaml",
                "session_id": name,
            }
            if consent
            else {"verified": False}
        )
    payload["hashes"]["manifest_core_sha256"] = _manifest_core_hash(payload)
    path = root / f"{name}_capture_manifest.json"
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def _write_json(path: Path, payload: dict) -> Path:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def _dataset_audit() -> dict:
    return {
        "schema": "tfg.yolo26.dataset-audit.v1",
        "ok": True,
        "dataset": "/tmp/dataset",
        "classes": list(CANONICAL_CLASSES),
        "totals": {"images": 27, "labels": 27, "annotations": 54},
        "splits": {
            split: {
                "image_count": 9,
                "label_count": 9,
                "annotation_count": 18,
                "class_counts": {name: 2 for name in CANONICAL_CLASSES},
            }
            for split in ("train", "val", "test")
        },
        "class_balance": [
            {"class_id": index, "name": name, "count": 6, "fraction": 0.111111}
            for index, name in enumerate(CANONICAL_CLASSES)
        ],
        "errors": [],
        "warnings": [],
    }


def _evaluation(weights_hash: str) -> dict:
    labels = [*CANONICAL_CLASSES, "background"]
    size = len(labels)
    return {
        "schema": "tfg.yolo26.lab-evaluation.v1",
        "mode": "completed",
        "ok": True,
        "classes": list(CANONICAL_CLASSES),
        "hashes": {"weights_sha256": weights_hash},
        "quality": {
            "map50_95": 0.61,
            "map50": 0.82,
            "precision": 0.8,
            "recall": 0.78,
            "confusion_matrix": [
                [1.0 if row == column else 0.0 for column in range(size)]
                for row in range(size)
            ],
            "confusion_matrix_labels": labels,
        },
        "latency": {"cpu": {"status": "measured", "latency_ms_p95": 40.0}},
    }


def _acceptance() -> dict:
    return {
        "schema": "tfg.yolo26.lab-acceptance.v1",
        "accepted": True,
        "required_classes": list(CANONICAL_CLASSES),
        "failing_required_classes": [],
        "disable_classes": [],
        "per_class": [
            {
                "class": name,
                "passed": True,
                "required": True,
                "failed_metrics": [],
                "metrics": {"precision": 0.8, "recall": 0.8},
                "thresholds": {"precision": 0.5, "recall": 0.5},
            }
            for name in CANONICAL_CLASSES
        ],
    }


def _env_lock() -> dict:
    return {
        "schema": "tfg.yolo26.python-env-lock.v1",
        "created_at": "2026-06-20T10:00:00Z",
        "requested_ultralytics_spec": "ultralytics==26.0.0",
        "resolved": {
            "ultralytics": "26.0.0",
            "torch": "3.0.0",
            "opencv-python": "4.12.0",
        },
        "freeze": "perception-python.lock.txt",
    }


def _write_bundle(tmp_path: Path) -> dict[str, Path]:
    weights = tmp_path / "yolo26_lab.onnx"
    weights.write_bytes(b"accepted-runtime-artifact")
    weights_hash = _sha256_file(weights)
    evaluation = _write_json(tmp_path / "evaluation.json", _evaluation(weights_hash))
    acceptance = _write_json(tmp_path / "acceptance.json", _acceptance())
    deployment = _write_json(
        tmp_path / "deployment_manifest.json",
        {
            "schema": "tfg.yolo26.deployment-manifest.v1",
            "accepted": True,
            "created_at": "2026-06-20T10:00:00Z",
            "classes": list(CANONICAL_CLASSES),
            "source": {
                "weights_sha256": weights_hash,
                "evaluation_report_sha256": _sha256_file(evaluation),
                "acceptance_report_sha256": _sha256_file(acceptance),
            },
            "artifacts": {
                "pytorch": {
                    "format": "pytorch",
                    "filename": "yolo26_lab.pt",
                    "sha256": _sha256_bytes(b"source-weights"),
                    "bytes": 14,
                },
                "onnx": {
                    "format": "onnx",
                    "filename": weights.name,
                    "sha256": weights_hash,
                    "bytes": weights.stat().st_size,
                },
            },
        },
    )
    training = _write_json(
        tmp_path / "training.json",
        {
            "schema": "tfg.yolo26.lab-training.v1",
            "mode": "completed",
            "ok": True,
            "classes": list(CANONICAL_CLASSES),
            "hashes": {"weights_sha256": weights_hash},
        },
    )
    return {
        "capture_ball": _write_capture(tmp_path, "ball-session", ["ball"]),
        "capture_person": _write_capture(
            tmp_path, "person-session", ["person"], consent=True
        ),
        "dataset_audit": _write_json(tmp_path / "dataset_audit.json", _dataset_audit()),
        "training": training,
        "weights": weights,
        "evaluation": evaluation,
        "acceptance": acceptance,
        "deployment": deployment,
        "env_lock": _write_json(tmp_path / "perception-env-lock.json", _env_lock()),
    }


def _report(paths: dict[str, Path]) -> dict:
    return build_readiness_report(
        capture_manifests=[paths["capture_ball"], paths["capture_person"]],
        dataset_audit=paths["dataset_audit"],
        training_report=paths["training"],
        weights=paths["weights"],
        evaluation_report=paths["evaluation"],
        acceptance_report=paths["acceptance"],
        deployment_manifest=paths["deployment"],
        env_lock=paths["env_lock"],
    )


def test_readiness_report_accepts_coherent_offline_pipeline(tmp_path: Path) -> None:
    paths = _write_bundle(tmp_path)

    report = _report(paths)
    markdown = report_to_markdown(report)

    assert report["schema"] == REPORT_SCHEMA
    assert report["ready"] is True
    assert set(report["gates"]) == {
        "capture",
        "dataset_audit",
        "training_hash",
        "evaluation",
        "acceptance",
        "deployment_manifest",
        "env_lock",
        "person_governance",
    }
    assert all(gate["ok"] for gate in report["gates"].values())
    assert "READY" in markdown
    assert report["hashes"]["weights_sha256"] == _sha256_file(paths["weights"])


def test_readiness_fails_closed_when_person_capture_has_no_consent(
    tmp_path: Path,
) -> None:
    paths = _write_bundle(tmp_path)
    paths["capture_person"] = _write_capture(
        tmp_path, "bad-person-session", ["person"], consent=False
    )

    report = _report(paths)

    assert report["ready"] is False
    assert any(
        "person capture requires verified consent" in item
        for item in report["failures"]
    )


def test_readiness_fails_on_hash_inconsistency(tmp_path: Path) -> None:
    paths = _write_bundle(tmp_path)
    evaluation = json.loads(paths["evaluation"].read_text(encoding="utf-8"))
    evaluation["hashes"]["weights_sha256"] = _sha256_bytes(b"different")
    paths["evaluation"].write_text(json.dumps(evaluation), encoding="utf-8")

    report = _report(paths)

    assert report["ready"] is False
    assert any("evaluation weights hash" in item for item in report["failures"])
    assert any(
        "deployment source evaluation report hash" in item
        for item in report["failures"]
    )


def test_readiness_fails_on_missing_dataset_class_or_disabled_acceptance(
    tmp_path: Path,
) -> None:
    paths = _write_bundle(tmp_path)
    audit = json.loads(paths["dataset_audit"].read_text(encoding="utf-8"))
    audit["class_balance"][0]["count"] = 0
    paths["dataset_audit"].write_text(json.dumps(audit), encoding="utf-8")
    acceptance = json.loads(paths["acceptance"].read_text(encoding="utf-8"))
    acceptance["disable_classes"] = ["person"]
    paths["acceptance"].write_text(json.dumps(acceptance), encoding="utf-8")

    report = _report(paths)

    assert report["ready"] is False
    assert any("classes without annotations" in item for item in report["failures"])
    assert any("disabled classes" in item for item in report["failures"])


def test_cli_writes_json_and_markdown_and_uses_exit_codes(tmp_path: Path) -> None:
    paths = _write_bundle(tmp_path)
    output = tmp_path / "readiness.json"
    markdown = tmp_path / "readiness.md"

    exit_code = main(
        [
            "--capture-manifest",
            str(paths["capture_ball"]),
            "--capture-manifest",
            str(paths["capture_person"]),
            "--dataset-audit",
            str(paths["dataset_audit"]),
            "--training-report",
            str(paths["training"]),
            "--weights",
            str(paths["weights"]),
            "--evaluation-report",
            str(paths["evaluation"]),
            "--acceptance-report",
            str(paths["acceptance"]),
            "--deployment-manifest",
            str(paths["deployment"]),
            "--env-lock",
            str(paths["env_lock"]),
            "--output",
            str(output),
            "--markdown-output",
            str(markdown),
        ]
    )

    assert exit_code == 0
    assert json.loads(output.read_text(encoding="utf-8"))["ready"] is True
    assert "YOLO26 readiness report" in markdown.read_text(encoding="utf-8")

    bad_capture = _write_capture(
        tmp_path, "person-without-consent", ["person"], consent=False
    )
    assert (
        main(
            [
                "--capture-manifest",
                str(bad_capture),
                "--dataset-audit",
                str(paths["dataset_audit"]),
                "--training-report",
                str(paths["training"]),
                "--weights",
                str(paths["weights"]),
                "--evaluation-report",
                str(paths["evaluation"]),
                "--acceptance-report",
                str(paths["acceptance"]),
                "--deployment-manifest",
                str(paths["deployment"]),
                "--env-lock",
                str(paths["env_lock"]),
                "--output",
                str(tmp_path / "bad.json"),
            ]
        )
        == 1
    )


def test_wrapper_is_allowlisted_offline_entrypoint() -> None:
    content = WRAPPER.read_text(encoding="utf-8")

    assert "set -Eeuo pipefail" in content
    assert "tools/yolo26_readiness_report.py" in content
    assert "ros2 " not in content
    assert "curl " not in content
    assert "wget " not in content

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


def _evaluation(
    *,
    config: Path,
    dataset_yaml: Path,
    dataset_manifest: Path,
    weights: Path,
    dataset_hash: str,
) -> dict:
    labels = [*CANONICAL_CLASSES, "background"]
    size = len(labels)
    return {
        "schema": "tfg.yolo26.lab-evaluation.v1",
        "mode": "completed",
        "ok": True,
        "classes": list(CANONICAL_CLASSES),
        "inputs": {
            "config": str(config.resolve()),
            "dataset_yaml": str(dataset_yaml.resolve()),
            "dataset_manifest": str(dataset_manifest.resolve()),
            "weights": str(weights.resolve()),
        },
        "hashes": {
            "config_sha256": _sha256_file(config),
            "dataset_yaml_sha256": _sha256_file(dataset_yaml),
            "dataset_manifest_sha256": _sha256_file(dataset_manifest),
            "dataset_sha256": dataset_hash,
            "weights_sha256": _sha256_file(weights),
        },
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
        "latency": {
            "cpu": {
                "status": "measured",
                "device": "cpu",
                "latency_ms_p95": 40.0,
                "fps": 25.0,
            },
            "gpu": {
                "status": "unavailable",
                "device": "0",
                "error": "RuntimeError: CUDA unavailable in offline fixture",
            },
        },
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


def _write_bundle(tmp_path: Path, *, config: Path | None = None) -> dict[str, Path]:
    config = config or ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"
    source = tmp_path / "reviewed-source"
    source.mkdir()
    source_yaml = source / "data.yaml"
    source_yaml.write_text(
        json.dumps({"names": list(CANONICAL_CLASSES)}), encoding="utf-8"
    )
    review = {
        "schema": "tfg.yolo26.reviewed-annotation-import.v1",
        "ok": True,
        "classes": list(CANONICAL_CLASSES),
        "review": {"accepted_images": 9, "explicit_decisions": 9},
        "safety": {
            "offline_only": True,
            "autolabel_used": False,
            "network_used": False,
            "model_loaded": False,
            "training_started": False,
        },
        "hashes": {"config_sha256": _sha256_file(config)},
    }
    review["hashes"]["manifest_core_sha256"] = _manifest_core_hash(review)
    _write_json(source / "reviewed_import_manifest.json", review)

    prepared = tmp_path / "prepared"
    prepared.mkdir()
    dataset_yaml = prepared / "dataset.yaml"
    dataset_yaml.write_text(
        json.dumps({"path": ".", "names": list(CANONICAL_CLASSES)}),
        encoding="utf-8",
    )
    dataset_hash = _sha256_bytes(b"frozen-reviewed-dataset")
    dataset_manifest = _write_json(
        prepared / "dataset_manifest.json",
        {
            "schema": "tfg.yolo26.lab-dataset-preparation.v1",
            "ok": True,
            "classes": list(CANONICAL_CLASSES),
            "source_yaml": str(source_yaml.resolve()),
            "dataset_yaml": str(dataset_yaml.resolve()),
            "hashes": {
                "config_sha256": _sha256_file(config),
                "dataset_sha256": dataset_hash,
            },
        },
    )

    best_weights = tmp_path / "best.pt"
    last_weights = tmp_path / "last.pt"
    best_weights.write_bytes(b"accepted-training-weights")
    last_weights.write_bytes(b"final-training-checkpoint")
    evaluation = _write_json(
        tmp_path / "evaluation.json",
        _evaluation(
            config=config,
            dataset_yaml=dataset_yaml,
            dataset_manifest=dataset_manifest,
            weights=best_weights,
            dataset_hash=dataset_hash,
        ),
    )
    acceptance_payload = _acceptance()
    acceptance_payload["source"] = {
        "evaluation_report_sha256": _sha256_file(evaluation),
        "config_sha256": _sha256_file(config),
        "weights_sha256": _sha256_file(best_weights),
        "dataset_yaml_sha256": _sha256_file(dataset_yaml),
        "dataset_manifest_sha256": _sha256_file(dataset_manifest),
        "dataset_sha256": dataset_hash,
    }
    acceptance = _write_json(tmp_path / "acceptance.json", acceptance_payload)
    weights = tmp_path / "yolo26_lab.onnx"
    weights.write_bytes(b"accepted-runtime-artifact")
    deployment = _write_json(
        tmp_path / "deployment_manifest.json",
        {
            "schema": "tfg.yolo26.deployment-manifest.v1",
            "accepted": True,
            "created_at": "2026-06-20T10:00:00Z",
            "classes": list(CANONICAL_CLASSES),
            "source": {
                "hash_algorithm": "sha256",
                "weights_sha256": _sha256_file(best_weights),
                "config_sha256": _sha256_file(config),
                "dataset_yaml_sha256": _sha256_file(dataset_yaml),
                "dataset_manifest_sha256": _sha256_file(dataset_manifest),
                "dataset_sha256": dataset_hash,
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
                    "sha256": _sha256_file(weights),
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
            "hashes": {"weights_sha256": _sha256_file(best_weights)},
            "artifacts": {
                "best": {
                    "path": str(best_weights.resolve()),
                    "sha256": _sha256_file(best_weights),
                    "bytes": best_weights.stat().st_size,
                },
                "last": {
                    "path": str(last_weights.resolve()),
                    "sha256": _sha256_file(last_weights),
                    "bytes": last_weights.stat().st_size,
                },
            },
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


def _report(paths: dict[str, Path], **options: object) -> dict:
    return build_readiness_report(
        capture_manifests=[paths["capture_ball"], paths["capture_person"]],
        dataset_audit=paths["dataset_audit"],
        training_report=paths["training"],
        weights=paths["weights"],
        evaluation_report=paths["evaluation"],
        acceptance_report=paths["acceptance"],
        deployment_manifest=paths["deployment"],
        env_lock=paths["env_lock"],
        **options,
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
        "runtime_benchmark",
        "reviewed_dataset",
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


def test_readiness_rejects_plan_only_or_incomplete_training_provenance(
    tmp_path: Path,
) -> None:
    paths = _write_bundle(tmp_path)
    training = json.loads(paths["training"].read_text(encoding="utf-8"))
    training["mode"] = "plan"
    training["ok"] = False
    paths["training"].write_text(json.dumps(training), encoding="utf-8")

    report = _report(paths)

    assert report["ready"] is False
    assert any("not plan-only" in item for item in report["failures"])

    training["mode"] = "completed"
    training["ok"] = True
    del training["artifacts"]["last"]
    paths["training"].write_text(json.dumps(training), encoding="utf-8")
    report = _report(paths)

    assert report["ready"] is False
    assert any("artifacts.last" in item for item in report["failures"])


def test_readiness_requires_measured_gpu_benchmark_for_gpu_deployment(
    tmp_path: Path,
) -> None:
    config = tmp_path / "gpu-pipeline.yaml"
    config.write_text(
        (ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml")
        .read_text(encoding="utf-8")
        .replace("    device: cpu", "    device: '0'"),
        encoding="utf-8",
    )
    paths = _write_bundle(tmp_path, config=config)

    report = _report(paths)

    assert report["ready"] is False
    assert any(
        "gpu runtime benchmark is unavailable" in item for item in report["failures"]
    )


def test_readiness_rejects_runtime_latency_over_budget(tmp_path: Path) -> None:
    paths = _write_bundle(tmp_path)
    evaluation = json.loads(paths["evaluation"].read_text(encoding="utf-8"))
    evaluation["latency"]["cpu"]["latency_ms_p95"] = 251.0
    paths["evaluation"].write_text(json.dumps(evaluation), encoding="utf-8")

    report = _report(paths, max_benchmark_p95_ms=250.0)

    assert report["ready"] is False
    assert any("exceeds 250.000 ms" in item for item in report["failures"])


def test_readiness_blocks_without_reviewed_dataset_or_accepted_export(
    tmp_path: Path,
) -> None:
    paths = _write_bundle(tmp_path)
    reviewed_manifest = tmp_path / "reviewed-source" / "reviewed_import_manifest.json"
    reviewed_manifest.unlink()

    report = _report(paths)

    assert report["ready"] is False
    assert any(
        "reviewed import manifest does not exist" in item for item in report["failures"]
    )

    unaccepted = tmp_path / "unaccepted"
    unaccepted.mkdir()
    paths = _write_bundle(unaccepted)
    deployment = json.loads(paths["deployment"].read_text(encoding="utf-8"))
    deployment["accepted"] = False
    paths["deployment"].write_text(json.dumps(deployment), encoding="utf-8")
    report = _report(paths)

    assert report["ready"] is False
    assert any(
        "deployment manifest is not accepted" in item for item in report["failures"]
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

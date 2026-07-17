from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from export_yolo26_lab import (
    DeploymentError,
    build_export_plan,
    execute_export,
    main,
    verify_deployment_manifest,
)
from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    compute_prepared_dataset_hash,
)
from yolo26_acceptance_gate import build_acceptance_report


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reports(
    tmp_path: Path, weights: Path, *, config: Path = CONFIG
) -> tuple[Path, Path]:
    dataset = tmp_path / "dataset"
    (dataset / "images" / "test").mkdir(parents=True)
    (dataset / "labels" / "test").mkdir(parents=True)
    dataset_yaml = dataset / "dataset.yaml"
    dataset_yaml.write_text(
        json.dumps({"names": list(CANONICAL_CLASSES)}), encoding="utf-8"
    )
    (dataset / "images" / "test" / "frame.jpg").write_bytes(b"frame")
    (dataset / "labels" / "test" / "frame.txt").write_text(
        "0 0.5 0.5 0.1 0.1\n", encoding="utf-8"
    )
    dataset_manifest = dataset / "dataset_manifest.json"
    dataset_manifest.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.lab-dataset-preparation.v1",
                "ok": True,
                "classes": list(CANONICAL_CLASSES),
                "dataset_yaml": str(dataset_yaml.resolve()),
                "hashes": {
                    "config_sha256": _sha256(config),
                    "dataset_sha256": compute_prepared_dataset_hash(dataset),
                },
            }
        ),
        encoding="utf-8",
    )
    labels = [*CANONICAL_CLASSES, "background"]
    matrix = [[0.0] * len(labels) for _ in labels]
    for index in range(len(CANONICAL_CLASSES)):
        matrix[index][index] = 10.0
    evaluation = tmp_path / "evaluation.json"
    acceptance = tmp_path / "acceptance.json"
    evaluation.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.lab-evaluation.v1",
                "mode": "completed",
                "ok": True,
                "classes": list(CANONICAL_CLASSES),
                "inputs": {
                    "config": str(config.resolve()),
                    "dataset_yaml": str(dataset_yaml.resolve()),
                    "weights": str(weights.resolve()),
                },
                "hashes": {
                    "config_sha256": _sha256(config),
                    "dataset_yaml_sha256": _sha256(dataset_yaml),
                    "weights_sha256": _sha256(weights),
                },
                "quality": {
                    "confusion_matrix": matrix,
                    "confusion_matrix_labels": labels,
                },
            }
        ),
        encoding="utf-8",
    )
    acceptance.write_text(
        json.dumps(build_acceptance_report(config, evaluation)),
        encoding="utf-8",
    )
    return evaluation, acceptance


class _FakeExportModel:
    def __init__(self, weights: str, export_root: Path) -> None:
        self.weights = weights
        self.export_root = export_root
        self.calls: list[dict[str, object]] = []

    def export(self, **options: object) -> str:
        self.calls.append(options)
        suffix = ".onnx" if options["format"] == "onnx" else ".engine"
        artifact = self.export_root / f"fake{suffix}"
        artifact.write_bytes(f"artifact-{options['format']}".encode())
        return str(artifact)


class _WrongSuffixExportModel:
    def __init__(self, export_root: Path) -> None:
        self.export_root = export_root

    def export(self, **_options: object) -> str:
        artifact = self.export_root / "wrong.pt"
        artifact.write_bytes(b"not-an-export")
        return str(artifact)


def test_export_plan_requires_exact_accepted_weights(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)

    plan = build_export_plan(
        CONFIG,
        weights,
        evaluation,
        acceptance,
        tmp_path / "bundle",
    )

    assert plan["accepted"] is True
    assert plan["formats"] == ["onnx"]
    assert plan["options"]["onnx"]["opset"] == 17
    assert plan["hashes"]["weights_sha256"] == _sha256(weights)
    assert plan["hashes"]["dataset_sha256"] == compute_prepared_dataset_hash(
        tmp_path / "dataset"
    )

    weights.write_bytes(b"tampered")
    with pytest.raises(DeploymentError, match="does not match"):
        build_export_plan(
            CONFIG,
            weights,
            evaluation,
            acceptance,
            tmp_path / "other-bundle",
        )


def test_export_rejects_partial_or_disabled_class_acceptance(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    payload = json.loads(acceptance.read_text(encoding="utf-8"))
    payload["disable_classes"] = ["cup"]
    acceptance.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DeploymentError, match="verdict"):
        build_export_plan(
            CONFIG,
            weights,
            evaluation,
            acceptance,
            tmp_path / "bundle",
        )


def test_execute_creates_hashed_bundle_and_verifies_artifacts(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    output = tmp_path / "bundle"
    plan = build_export_plan(
        CONFIG,
        weights,
        evaluation,
        acceptance,
        output,
        formats=("onnx", "engine"),
    )
    models: list[_FakeExportModel] = []

    def factory(path: str) -> _FakeExportModel:
        model = _FakeExportModel(path, tmp_path)
        models.append(model)
        return model

    report = execute_export(plan, model_factory=factory)

    manifest = Path(report["manifest"])
    assert manifest.is_file()
    model = models[0]
    assert model.weights == str((output / "yolo26_lab.pt").resolve())
    assert [call["format"] for call in model.calls] == ["onnx", "engine"]
    for artifact_name in ("yolo26_lab.pt", "yolo26_lab.onnx", "yolo26_lab.engine"):
        artifact = output / artifact_name
        assert artifact.is_file()
        verified = verify_deployment_manifest(manifest, artifact)
        assert verified["ok"] is True

    (output / "yolo26_lab.onnx").write_bytes(b"tampered")
    with pytest.raises(DeploymentError, match="hash"):
        verify_deployment_manifest(manifest, output / "yolo26_lab.onnx")


def test_export_rejects_unbound_stale_or_forged_acceptance(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)

    payload = json.loads(acceptance.read_text(encoding="utf-8"))
    payload.pop("source")
    acceptance.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(DeploymentError, match="unbound"):
        build_export_plan(CONFIG, weights, evaluation, acceptance, tmp_path / "unbound")

    acceptance.write_text(
        json.dumps(build_acceptance_report(CONFIG, evaluation)), encoding="utf-8"
    )
    evaluation.write_text(
        evaluation.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )
    with pytest.raises(DeploymentError, match="stale"):
        build_export_plan(CONFIG, weights, evaluation, acceptance, tmp_path / "stale")


def test_export_rejects_stale_dataset_and_revalidates_before_execution(
    tmp_path: Path,
) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    plan = build_export_plan(
        CONFIG, weights, evaluation, acceptance, tmp_path / "bundle"
    )
    (tmp_path / "dataset" / "labels" / "test" / "frame.txt").write_text(
        "0 0.4 0.4 0.2 0.2\n", encoding="utf-8"
    )

    with pytest.raises(DeploymentError, match="stale"):
        execute_export(
            plan,
            model_factory=lambda _path: (_ for _ in ()).throw(
                AssertionError("stale plan must not load a model")
            ),
        )
    assert not (tmp_path / "bundle").exists()


def test_verify_rejects_unbound_manifest(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    output = tmp_path / "bundle"
    report = execute_export(
        build_export_plan(CONFIG, weights, evaluation, acceptance, output),
        model_factory=lambda path: _FakeExportModel(path, tmp_path),
    )
    manifest = Path(report["manifest"])
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["source"].pop("dataset_sha256")
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(DeploymentError, match="unbound"):
        verify_deployment_manifest(manifest, output / "yolo26_lab.pt")


def test_verify_non_pytorch_artifact_requires_intact_bundled_weights(
    tmp_path: Path,
) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    output = tmp_path / "bundle"
    report = execute_export(
        build_export_plan(
            CONFIG,
            weights,
            evaluation,
            acceptance,
            output,
            formats=("onnx",),
        ),
        model_factory=lambda path: _FakeExportModel(path, tmp_path),
    )
    manifest = Path(report["manifest"])
    (output / "yolo26_lab.pt").write_bytes(b"tampered")

    with pytest.raises(DeploymentError, match="bundled deployment weights"):
        verify_deployment_manifest(manifest, output / "yolo26_lab.onnx")


def test_execute_rejects_export_artifact_with_wrong_suffix(tmp_path: Path) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    plan = build_export_plan(
        CONFIG, weights, evaluation, acceptance, tmp_path / "bundle"
    )

    with pytest.raises(DeploymentError, match="unexpected suffix"):
        execute_export(
            plan,
            model_factory=lambda _path: _WrongSuffixExportModel(tmp_path),
        )


def test_dry_run_and_verify_cli_never_download_or_load_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"accepted-weights")
    evaluation, acceptance = _reports(tmp_path, weights)
    output = tmp_path / "bundle"
    report = tmp_path / "plan.json"

    exit_code = main(
        [
            "export",
            "--config",
            str(CONFIG),
            "--weights",
            str(weights),
            "--evaluation-report",
            str(evaluation),
            "--acceptance-report",
            str(acceptance),
            "--output",
            str(output),
            "--dry-run",
            "--report",
            str(report),
        ],
        model_factory=lambda _path: (_ for _ in ()).throw(
            AssertionError("dry-run must not load a model")
        ),
    )

    assert exit_code == 0
    assert json.loads(report.read_text(encoding="utf-8"))["mode"] == "plan"
    assert not output.exists()
    assert capsys.readouterr().err == ""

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
from prepare_yolo26_lab_dataset import CANONICAL_CLASSES


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reports(tmp_path: Path, weights: Path) -> tuple[Path, Path]:
    evaluation = tmp_path / "evaluation.json"
    acceptance = tmp_path / "acceptance.json"
    evaluation.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.lab-evaluation.v1",
                "mode": "completed",
                "ok": True,
                "classes": list(CANONICAL_CLASSES),
                "hashes": {"weights_sha256": _sha256(weights)},
            }
        ),
        encoding="utf-8",
    )
    acceptance.write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.lab-acceptance.v1",
                "accepted": True,
                "required_classes": list(CANONICAL_CLASSES),
                "failing_required_classes": [],
                "disable_classes": [],
            }
        ),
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

    with pytest.raises(DeploymentError, match="disabled"):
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
    model = _FakeExportModel(str(weights), tmp_path)

    report = execute_export(plan, model_factory=lambda _path: model)

    manifest = Path(report["manifest"])
    assert manifest.is_file()
    assert model.weights == str(weights.resolve())
    assert [call["format"] for call in model.calls] == ["onnx", "engine"]
    for artifact_name in ("yolo26_lab.pt", "yolo26_lab.onnx", "yolo26_lab.engine"):
        artifact = output / artifact_name
        assert artifact.is_file()
        verified = verify_deployment_manifest(manifest, artifact)
        assert verified["ok"] is True

    (output / "yolo26_lab.onnx").write_bytes(b"tampered")
    with pytest.raises(DeploymentError, match="hash"):
        verify_deployment_manifest(manifest, output / "yolo26_lab.onnx")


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

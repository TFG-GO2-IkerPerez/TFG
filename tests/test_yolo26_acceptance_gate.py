"""Tests de la puerta de aceptacion por clase YOLO26 (doc operations/10 Gate 2).

Offline: sin red, sin Ultralytics, sin pesos.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    compute_prepared_dataset_hash,
)
from yolo26_acceptance_gate import (
    AcceptanceError,
    acceptance_from_evaluation_report,
    build_acceptance_report,
    compute_acceptance,
    load_acceptance_thresholds,
    main,
    per_class_from_confusion_matrix,
    per_class_from_val_metrics,
)


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "perception" / "yolo26_lab_dataset.yaml"


def test_per_class_from_confusion_matrix_rows_predicted() -> None:
    labels = ["ball", "bottle", "background"]
    # filas = predicho, columnas = verdad.
    matrix = [
        [8.0, 1.0, 2.0],  # pred ball
        [1.0, 5.0, 1.0],  # pred bottle
        [2.0, 2.0, 0.0],  # pred background
    ]
    metrics = per_class_from_confusion_matrix(matrix, labels)
    ball = metrics["ball"]
    assert ball["tp"] == 8.0
    assert ball["fp"] == 3.0  # 11 fila - 8
    assert ball["fn"] == 3.0  # 11 col - 8
    assert ball["precision"] == pytest.approx(0.7273, abs=1e-3)
    assert ball["recall"] == pytest.approx(0.7273, abs=1e-3)
    bottle = metrics["bottle"]
    assert bottle["precision"] == pytest.approx(5 / 7, abs=1e-3)
    assert bottle["recall"] == pytest.approx(5 / 8, abs=1e-3)
    assert "background" not in metrics


def test_predicted_axis_cols_transposes() -> None:
    labels = ["ball", "bottle", "background"]
    matrix = [
        [8.0, 1.0, 2.0],
        [1.0, 5.0, 1.0],
        [2.0, 2.0, 0.0],
    ]
    rows = per_class_from_confusion_matrix(matrix, labels, predicted_axis="rows")
    cols = per_class_from_confusion_matrix(matrix, labels, predicted_axis="cols")
    # En esta matriz no simetrica, precision y recall se intercambian al transponer.
    assert cols["bottle"]["precision"] == pytest.approx(rows["bottle"]["recall"])
    assert cols["bottle"]["recall"] == pytest.approx(rows["bottle"]["precision"])


def test_confusion_matrix_validation() -> None:
    with pytest.raises(AcceptanceError):
        per_class_from_confusion_matrix([[1.0, 2.0]], ["a", "b"])  # no cuadrada
    with pytest.raises(AcceptanceError):
        per_class_from_confusion_matrix([[1.0]], ["a"], predicted_axis="diagonal")
    with pytest.raises(AcceptanceError):
        per_class_from_confusion_matrix([], [])  # vacia


def test_class_never_predicted_fails_the_gate() -> None:
    # Propiedad de seguridad: una clase que existe en verdad-terreno pero que el
    # modelo NUNCA predice (suma de fila 0) tiene recall 0 y debe fallar la puerta,
    # nunca colarse como aceptada.
    labels = ["ball", "bottle", "background"]
    matrix = [
        [9.0, 0.0, 0.0],  # pred ball
        [0.0, 0.0, 0.0],  # pred bottle: nunca se predice
        [0.0, 7.0, 0.0],  # bottle real cae todo en background-ish (col bottle=7)
    ]
    metrics = per_class_from_confusion_matrix(matrix, labels)
    assert metrics["bottle"]["present"] is True  # hay 7 ejemplos reales
    assert metrics["bottle"]["recall"] == 0.0
    verdict = compute_acceptance(
        metrics, {"ball": {"recall": 0.5}, "bottle": {"recall": 0.5}}
    )
    assert verdict["accepted"] is False
    assert "bottle" in verdict["failing_required_classes"]


def test_non_canonical_detected_class_is_ignored_by_gate() -> None:
    # Una clase detectada que no esta en los umbrales (no canonica) no afecta al
    # veredicto: la puerta solo evalua las clases con umbral definido.
    per_class = {
        "ball": {"precision": 0.9, "recall": 0.9},
        "intruder_class": {"precision": 0.0, "recall": 0.0},
    }
    verdict = compute_acceptance(per_class, {"ball": {"precision": 0.5, "recall": 0.5}})
    assert verdict["accepted"] is True
    assert verdict["disable_classes"] == []


def test_compute_acceptance_per_class_gate() -> None:
    per_class = {
        "ball": {"precision": 0.8, "recall": 0.8},
        "bottle": {"precision": 0.71, "recall": 0.6},
    }
    thresholds = {
        "ball": {"precision": 0.5, "recall": 0.5},
        "bottle": {"precision": 0.8, "recall": 0.5},  # bottle no llega en precision
    }
    verdict = compute_acceptance(per_class, thresholds)
    assert verdict["accepted"] is False
    assert verdict["failing_required_classes"] == ["bottle"]
    assert verdict["disable_classes"] == ["bottle"]
    by_class = {item["class"]: item for item in verdict["per_class"]}
    assert by_class["ball"]["passed"] is True
    assert "precision" in by_class["bottle"]["failed_metrics"]


def test_compute_acceptance_is_fail_closed_on_missing_metric() -> None:
    # Umbral pide map50 pero la metrica no esta -> cuenta como 0 -> falla.
    per_class = {"ball": {"precision": 0.9, "recall": 0.9}}
    thresholds = {"ball": {"map50": 0.5}}
    verdict = compute_acceptance(per_class, thresholds)
    assert verdict["accepted"] is False
    assert "map50" in verdict["per_class"][0]["failed_metrics"]


def test_required_classes_subset_controls_acceptance() -> None:
    per_class = {
        "ball": {"precision": 0.9, "recall": 0.9},
        "cup": {"precision": 0.1, "recall": 0.1},
    }
    thresholds = {
        "ball": {"precision": 0.5, "recall": 0.5},
        "cup": {"precision": 0.5, "recall": 0.5},
    }
    # cup falla pero no es requerida -> el modelo se acepta, cup se deshabilita.
    verdict = compute_acceptance(per_class, thresholds, required_classes=("ball",))
    assert verdict["accepted"] is True
    assert verdict["failing_required_classes"] == []
    assert verdict["disable_classes"] == ["cup"]


def test_load_acceptance_thresholds_merges_defaults_and_overrides() -> None:
    config = {
        "evaluation": {
            "acceptance": {
                "default": {"precision": 0.5, "recall": 0.5},
                "per_class": {"button": {"precision": 0.6, "recall": 0.55}},
            }
        }
    }
    thresholds = load_acceptance_thresholds(config)
    assert set(thresholds) == set(CANONICAL_CLASSES)
    assert thresholds["button"] == {"precision": 0.6, "recall": 0.55}
    assert thresholds["ball"] == {"precision": 0.5, "recall": 0.5}


def test_per_class_from_val_metrics_with_fake_box() -> None:
    class _Box:
        ap_class_index = [0, 2]
        p = [0.9, 0.7]
        r = [0.8, 0.6]
        ap50 = [0.85, 0.65]
        ap = [0.6, 0.4]

    class _Metrics:
        box = _Box()

    names = ("ball", "bottle", "box")
    metrics = per_class_from_val_metrics(_Metrics(), names)
    assert metrics["ball"]["present"] is True
    assert metrics["ball"]["precision"] == 0.9
    assert metrics["ball"]["map50"] == 0.85
    assert metrics["bottle"]["present"] is False  # ausente del ap_class_index
    assert metrics["box"]["recall"] == 0.6


def _full_diagonal_report(weak_class: str | None = None) -> dict:
    labels = [*CANONICAL_CLASSES, "background"]
    size = len(labels)
    matrix = [[0.0] * size for _ in range(size)]
    for index, name in enumerate(CANONICAL_CLASSES):
        if name == weak_class:
            matrix[index][index] = 1.0
            matrix[size - 1][index] = 9.0  # casi todo predicho como background
        else:
            matrix[index][index] = 10.0
    return {
        "quality": {
            "confusion_matrix": matrix,
            "confusion_matrix_labels": labels,
        }
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_bound_evaluation(
    tmp_path: Path, config_path: Path, *, weak_class: str | None = None
) -> tuple[Path, Path, Path]:
    weights = tmp_path / "best.pt"
    weights.write_bytes(b"weights")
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
    (dataset / "dataset_manifest.json").write_text(
        json.dumps(
            {
                "schema": "tfg.yolo26.lab-dataset-preparation.v1",
                "ok": True,
                "classes": list(CANONICAL_CLASSES),
                "dataset_yaml": str(dataset_yaml.resolve()),
                "hashes": {
                    "config_sha256": _sha256(config_path),
                    "dataset_sha256": compute_prepared_dataset_hash(dataset),
                },
            }
        ),
        encoding="utf-8",
    )
    evaluation = tmp_path / "evaluation.json"
    payload = {
        **_full_diagonal_report(weak_class),
        "schema": "tfg.yolo26.lab-evaluation.v1",
        "mode": "completed",
        "ok": True,
        "classes": list(CANONICAL_CLASSES),
        "inputs": {
            "config": str(config_path.resolve()),
            "dataset_yaml": str(dataset_yaml.resolve()),
            "weights": str(weights.resolve()),
        },
        "hashes": {
            "config_sha256": _sha256(config_path),
            "dataset_yaml_sha256": _sha256(dataset_yaml),
            "weights_sha256": _sha256(weights),
        },
    }
    evaluation.write_text(json.dumps(payload), encoding="utf-8")
    return evaluation, weights, dataset


def test_acceptance_from_evaluation_report_accepts_strong_model() -> None:
    config = {
        "evaluation": {"acceptance": {"default": {"precision": 0.5, "recall": 0.5}}}
    }
    verdict = acceptance_from_evaluation_report(_full_diagonal_report(), config)
    assert verdict["accepted"] is True
    assert verdict["disable_classes"] == []


def test_acceptance_from_evaluation_report_rejects_weak_class() -> None:
    config = {
        "evaluation": {"acceptance": {"default": {"precision": 0.5, "recall": 0.5}}}
    }
    verdict = acceptance_from_evaluation_report(_full_diagonal_report("button"), config)
    assert verdict["accepted"] is False
    assert "button" in verdict["failing_required_classes"]


def test_bound_acceptance_covers_exact_evaluation_and_local_inputs(
    tmp_path: Path,
) -> None:
    config_path = CONFIG
    evaluation, weights, dataset = _write_bound_evaluation(tmp_path, config_path)

    report = build_acceptance_report(config_path, evaluation)

    assert report["accepted"] is True
    assert report["source"] == {
        "hash_algorithm": "sha256",
        "predicted_axis": "rows",
        "evaluation_report_sha256": _sha256(evaluation),
        "config_sha256": _sha256(config_path),
        "weights_sha256": _sha256(weights),
        "dataset_yaml_sha256": _sha256(dataset / "dataset.yaml"),
        "dataset_manifest_sha256": _sha256(dataset / "dataset_manifest.json"),
        "dataset_sha256": compute_prepared_dataset_hash(dataset),
    }


def test_bound_acceptance_rejects_stale_dataset_or_weights(tmp_path: Path) -> None:
    config_path = CONFIG
    evaluation, weights, dataset = _write_bound_evaluation(tmp_path, config_path)
    weights.write_bytes(b"changed")
    with pytest.raises(AcceptanceError, match="weights hash"):
        build_acceptance_report(config_path, evaluation)

    weights.write_bytes(b"weights")
    (dataset / "labels" / "test" / "frame.txt").write_text(
        "0 0.4 0.4 0.2 0.2\n", encoding="utf-8"
    )
    with pytest.raises(AcceptanceError, match="stale"):
        build_acceptance_report(config_path, evaluation)


def test_bound_acceptance_rejects_stale_config(tmp_path: Path) -> None:
    config_path = tmp_path / "pipeline.yaml"
    config_path.write_bytes(CONFIG.read_bytes())
    evaluation, _, _ = _write_bound_evaluation(tmp_path, config_path)
    build_acceptance_report(config_path, evaluation)
    config_path.write_bytes(config_path.read_bytes() + b"\n# changed\n")

    with pytest.raises(AcceptanceError, match="config hash"):
        build_acceptance_report(config_path, evaluation)


def test_cli_exit_codes(tmp_path: Path) -> None:
    config_path = CONFIG
    ok_report, _, _ = _write_bound_evaluation(tmp_path, config_path)
    assert (
        main(["--config", str(config_path), "--evaluation-report", str(ok_report)]) == 0
    )
    bad_root = tmp_path / "bad"
    bad_root.mkdir()
    bad_report, _, _ = _write_bound_evaluation(bad_root, config_path, weak_class="cone")
    assert (
        main(["--config", str(config_path), "--evaluation-report", str(bad_report)])
        == 1
    )


def test_cli_reports_error_without_traceback(tmp_path: Path, capsys) -> None:
    config_path = tmp_path / "pipeline.yaml"
    config_path.write_text("evaluation: {}\n", encoding="utf-8")
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps({"no_quality": True}), encoding="utf-8")
    assert main(["--config", str(config_path), "--evaluation-report", str(broken)]) == 2
    assert json.loads(capsys.readouterr().err)["ok"] is False

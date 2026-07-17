"""Puerta de aceptacion POR CLASE para un modelo YOLO26 (doc operations/10 Gate 2).

`evaluate_yolo26_lab.py` produce calidad agregada (mAP/precision/recall medios) y
una matriz de confusion. Pero el Gate 2 exige NO aprobar por la media global: cada
clase requerida debe cumplir su umbral, y una clase que falla se marca para
deshabilitar. Esta herramienta cubre exactamente ese hueco, desacoplada:

- Deriva precision/recall/F1 POR CLASE de la matriz de confusion del reporte de
  evaluacion (sin re-ejecutar el modelo), o de un objeto de metricas val (uso
  inline). Logica pura y testeable.
- Aplica umbrales por clase (de evaluation.acceptance del config) y emite un
  veredicto con las clases que aprueban, las que fallan y las que deshabilitar.

No descarga nada, no usa red, no importa Ultralytics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from prepare_yolo26_lab_dataset import (
    CANONICAL_CLASSES,
    DatasetPreparationError,
    compute_prepared_dataset_hash,
    load_pipeline_config,
)

REPORT_SCHEMA = "tfg.yolo26.lab-acceptance.v1"
EVALUATION_SCHEMA = "tfg.yolo26.lab-evaluation.v1"
DATASET_MANIFEST_SCHEMA = "tfg.yolo26.lab-dataset-preparation.v1"
# Umbrales minimos por defecto si el config no define evaluation.acceptance.
# Solo precision/recall: son derivables de la matriz de confusion sin re-evaluar.
DEFAULT_ACCEPTANCE = {"precision": 0.5, "recall": 0.5}


class AcceptanceError(ValueError):
    """Raised when acceptance inputs are missing or malformed."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_remote(value: str) -> bool:
    lowered = value.strip().lower()
    return "://" in lowered or lowered.startswith(("http:", "https:", "s3:", "gs:"))


def _local_file(path: Path, label: str) -> Path:
    if _is_remote(str(path)):
        raise AcceptanceError(f"{label} must be a local file")
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise AcceptanceError(f"{label} does not exist: {resolved}")
    return resolved


def _load_json_object(path: Path, label: str) -> tuple[dict[str, Any], str]:
    try:
        content = path.read_bytes()
        payload = json.loads(content.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AcceptanceError(f"cannot parse {label}: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise AcceptanceError(f"{label} must contain a JSON object")
    return payload, hashlib.sha256(content).hexdigest()


def _required_sha256(hashes: object, name: str, label: str) -> str:
    value = hashes.get(name) if isinstance(hashes, dict) else None
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise AcceptanceError(f"{label} must declare hashes.{name} as SHA-256")
    return value


def _reported_local_file(report: dict[str, Any], name: str, label: str) -> Path:
    inputs = report.get("inputs")
    value = inputs.get(name) if isinstance(inputs, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise AcceptanceError(f"evaluation report must declare inputs.{name}")
    return _local_file(Path(value), label)


def _validate_dataset_yaml(path: Path) -> None:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise AcceptanceError(f"cannot parse evaluated dataset YAML: {exc}") from exc
    names = payload.get("names") if isinstance(payload, dict) else None
    if isinstance(names, dict):
        try:
            indexed = sorted((int(key), value) for key, value in names.items())
        except (TypeError, ValueError) as exc:
            raise AcceptanceError("evaluated dataset class ids are invalid") from exc
        if [index for index, _value in indexed] != list(range(len(indexed))):
            raise AcceptanceError(
                "evaluated dataset class ids must be contiguous from zero"
            )
        ordered = [value for _index, value in indexed]
    elif isinstance(names, list):
        ordered = names
    else:
        raise AcceptanceError("evaluated dataset YAML must declare class names")
    if tuple(str(name) for name in ordered) != CANONICAL_CLASSES:
        raise AcceptanceError("evaluated dataset class order is not canonical")


@dataclass(frozen=True)
class VerifiedEvaluation:
    config_path: Path
    config: dict[str, Any]
    evaluation_path: Path
    evaluation: dict[str, Any]
    weights_path: Path
    dataset_yaml: Path
    dataset_manifest: Path
    hashes: dict[str, str]

    def source_binding(self, *, predicted_axis: str) -> dict[str, str]:
        if predicted_axis not in {"rows", "cols"}:
            raise AcceptanceError("predicted_axis must be 'rows' or 'cols'")
        return {
            "hash_algorithm": "sha256",
            "predicted_axis": predicted_axis,
            **self.hashes,
        }


def load_verified_evaluation(
    config_path: Path, evaluation_report: Path
) -> VerifiedEvaluation:
    """Load evaluation evidence and verify every local cryptographic binding."""

    config_path = _local_file(config_path, "pipeline config")
    evaluation_path = _local_file(evaluation_report, "evaluation report")
    try:
        config = load_pipeline_config(config_path)
    except DatasetPreparationError as exc:
        raise AcceptanceError(str(exc)) from exc
    evaluation, evaluation_hash = _load_json_object(
        evaluation_path, "evaluation report"
    )
    if evaluation.get("schema") != EVALUATION_SCHEMA:
        raise AcceptanceError("unexpected evaluation report schema")
    if evaluation.get("mode") != "completed" or evaluation.get("ok") is not True:
        raise AcceptanceError("evaluation report is not completed successfully")
    if tuple(evaluation.get("classes") or ()) != CANONICAL_CLASSES:
        raise AcceptanceError("evaluation class order is not canonical")

    reported_config = _reported_local_file(evaluation, "config", "evaluation config")
    if reported_config != config_path:
        raise AcceptanceError("evaluation report references a different config file")
    weights_path = _reported_local_file(evaluation, "weights", "evaluated weights")
    dataset_yaml = _reported_local_file(
        evaluation, "dataset_yaml", "evaluated dataset YAML"
    )
    _validate_dataset_yaml(dataset_yaml)
    hashes = evaluation.get("hashes")
    config_hash = _required_sha256(hashes, "config_sha256", "evaluation report")
    weights_hash = _required_sha256(hashes, "weights_sha256", "evaluation report")
    dataset_yaml_hash = _required_sha256(
        hashes, "dataset_yaml_sha256", "evaluation report"
    )
    for label, path, expected in (
        ("config", config_path, config_hash),
        ("weights", weights_path, weights_hash),
        ("dataset YAML", dataset_yaml, dataset_yaml_hash),
    ):
        if _sha256(path) != expected:
            raise AcceptanceError(
                f"evaluation {label} hash does not match current file"
            )

    dataset_manifest = _local_file(
        dataset_yaml.parent / "dataset_manifest.json", "prepared dataset manifest"
    )
    manifest, dataset_manifest_hash = _load_json_object(
        dataset_manifest, "prepared dataset manifest"
    )
    if (
        manifest.get("schema") != DATASET_MANIFEST_SCHEMA
        or manifest.get("ok") is not True
        or tuple(manifest.get("classes") or ()) != CANONICAL_CLASSES
    ):
        raise AcceptanceError("prepared dataset manifest is not valid and canonical")
    manifest_dataset_yaml = manifest.get("dataset_yaml")
    if not isinstance(manifest_dataset_yaml, str) or (
        Path(manifest_dataset_yaml).expanduser().resolve() != dataset_yaml
    ):
        raise AcceptanceError(
            "prepared dataset manifest references a different dataset YAML"
        )
    manifest_hashes = manifest.get("hashes")
    manifest_config_hash = _required_sha256(
        manifest_hashes, "config_sha256", "prepared dataset manifest"
    )
    dataset_hash = _required_sha256(
        manifest_hashes, "dataset_sha256", "prepared dataset manifest"
    )
    if manifest_config_hash != config_hash:
        raise AcceptanceError(
            "prepared dataset manifest does not match evaluation config"
        )
    try:
        current_dataset_hash = compute_prepared_dataset_hash(dataset_yaml.parent)
    except DatasetPreparationError as exc:
        raise AcceptanceError(str(exc)) from exc
    if current_dataset_hash != dataset_hash:
        raise AcceptanceError(
            "prepared dataset content is stale or does not match manifest"
        )
    if isinstance(hashes, dict) and "dataset_sha256" in hashes:
        evaluation_dataset_hash = _required_sha256(
            hashes, "dataset_sha256", "evaluation report"
        )
        if evaluation_dataset_hash != dataset_hash:
            raise AcceptanceError(
                "evaluation report does not match the prepared dataset"
            )

    return VerifiedEvaluation(
        config_path=config_path,
        config=config,
        evaluation_path=evaluation_path,
        evaluation=evaluation,
        weights_path=weights_path,
        dataset_yaml=dataset_yaml,
        dataset_manifest=dataset_manifest,
        hashes={
            "evaluation_report_sha256": evaluation_hash,
            "config_sha256": config_hash,
            "weights_sha256": weights_hash,
            "dataset_yaml_sha256": dataset_yaml_hash,
            "dataset_manifest_sha256": dataset_manifest_hash,
            "dataset_sha256": dataset_hash,
        },
    )


def _f1(precision: float, recall: float) -> float:
    total = precision + recall
    return (2.0 * precision * recall / total) if total > 0 else 0.0


def load_acceptance_thresholds(config: dict[str, Any]) -> dict[str, dict[str, float]]:
    """default + overrides por clase desde evaluation.acceptance del config."""

    evaluation = config.get("evaluation", {})
    acceptance = (
        evaluation.get("acceptance", {}) if isinstance(evaluation, dict) else {}
    )
    default = dict(DEFAULT_ACCEPTANCE)
    if isinstance(acceptance, dict) and isinstance(acceptance.get("default"), dict):
        default.update({str(k): float(v) for k, v in acceptance["default"].items()})
    per_class = acceptance.get("per_class", {}) if isinstance(acceptance, dict) else {}
    thresholds: dict[str, dict[str, float]] = {}
    for class_name in CANONICAL_CLASSES:
        merged = dict(default)
        override = per_class.get(class_name) if isinstance(per_class, dict) else None
        if isinstance(override, dict):
            merged.update({str(k): float(v) for k, v in override.items()})
        thresholds[class_name] = merged
    return thresholds


def per_class_from_confusion_matrix(
    matrix: list[list[float]],
    labels: list[str],
    *,
    predicted_axis: str = "rows",
) -> dict[str, dict[str, float]]:
    """precision/recall/F1/support por clase desde la matriz de confusion.

    Convencion (Ultralytics): por defecto filas = clase predicha, columnas = clase
    verdadera, y la ultima fila/columna es 'background'. Para la clase c:
      TP = M[c][c]; FP = suma_fila(c) - TP; FN = suma_columna(c) - TP.
    `predicted_axis='cols'` invierte la orientacion si tu matriz la usa al reves.
    """

    if predicted_axis not in {"rows", "cols"}:
        raise AcceptanceError("predicted_axis must be 'rows' or 'cols'")
    size = len(labels)
    if size == 0 or any(len(row) != size for row in matrix) or len(matrix) != size:
        raise AcceptanceError("confusion matrix must be square and match labels length")
    grid = [[float(value) for value in row] for row in matrix]
    if predicted_axis == "cols":
        grid = [[grid[j][i] for j in range(size)] for i in range(size)]
    metrics: dict[str, dict[str, float]] = {}
    for index, label in enumerate(labels):
        if label == "background":
            continue
        tp = grid[index][index]
        predicted_total = sum(grid[index])  # fila = predicho como esta clase
        actual_total = sum(grid[row][index] for row in range(size))  # col = verdad
        precision = tp / predicted_total if predicted_total > 0 else 0.0
        recall = tp / actual_total if actual_total > 0 else 0.0
        metrics[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(_f1(precision, recall), 4),
            "support": round(actual_total, 4),
            "tp": round(tp, 4),
            "fp": round(predicted_total - tp, 4),
            "fn": round(actual_total - tp, 4),
            "present": actual_total > 0,
        }
    return metrics


def _coerce_float(value: Any) -> float:
    current = value
    for _ in range(4):
        if isinstance(current, (int, float)):
            return float(current)
        try:
            current = current[0]
        except (TypeError, IndexError, KeyError):
            break
    try:
        return float(current)
    except (TypeError, ValueError):
        return 0.0


def per_class_from_val_metrics(
    metrics: Any, class_names: tuple[str, ...]
) -> dict[str, dict[str, float]]:
    """precision/recall/F1/AP por clase desde un objeto val (uso inline).

    Duck-typed: `metrics.box` con `ap_class_index` y arrays alineados `p`, `r`,
    `ap50`, `ap`. Clases ausentes quedan a cero (present=False).
    """

    box = getattr(metrics, "box", None)
    out: dict[str, dict[str, float]] = {
        name: {
            "precision": 0.0,
            "recall": 0.0,
            "f1": 0.0,
            "map50": 0.0,
            "map50_95": 0.0,
            "present": False,
        }
        for name in class_names
    }
    if box is None:
        return out
    index = list(getattr(box, "ap_class_index", []) or [])
    precisions = list(getattr(box, "p", []) or [])
    recalls = list(getattr(box, "r", []) or [])
    ap50s = list(getattr(box, "ap50", []) or [])
    aps = list(getattr(box, "ap", []) or [])
    for position, raw_id in enumerate(index):
        class_id = int(_coerce_float(raw_id))
        if not 0 <= class_id < len(class_names):
            continue

        def _at(values: list, idx: int = position) -> float:
            return _coerce_float(values[idx]) if idx < len(values) else 0.0

        precision = _at(precisions)
        recall = _at(recalls)
        out[class_names[class_id]] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(_f1(precision, recall), 4),
            "map50": round(_at(ap50s), 4),
            "map50_95": round(_at(aps), 4),
            "present": True,
        }
    return out


@dataclass(frozen=True)
class _ClassVerdict:
    name: str
    passed: bool
    failed_metrics: tuple[str, ...]
    metrics: dict[str, float]
    thresholds: dict[str, float]
    required: bool


def compute_acceptance(
    per_class_metrics: dict[str, dict[str, float]],
    thresholds: dict[str, dict[str, float]],
    *,
    required_classes: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Veredicto por clase (doc 10 Gate 2). Pura y fail-closed.

    Una clase pasa si cumple TODOS sus umbrales; una metrica ausente cuenta como
    0 (no se aprueba por omision). El modelo se acepta si todas las clases
    requeridas pasan; las que fallan se listan para deshabilitar.
    """

    required = required_classes if required_classes is not None else tuple(thresholds)
    verdicts: list[_ClassVerdict] = []
    for name in thresholds:
        class_metrics = per_class_metrics.get(name, {})
        failed = [
            metric_name
            for metric_name, minimum in sorted(thresholds[name].items())
            if float(class_metrics.get(metric_name, 0.0)) < float(minimum)
        ]
        verdicts.append(
            _ClassVerdict(
                name=name,
                passed=not failed,
                failed_metrics=tuple(failed),
                metrics={
                    k: float(v)
                    for k, v in class_metrics.items()
                    if isinstance(v, (int, float))
                },
                thresholds=thresholds[name],
                required=name in required,
            )
        )
    failing_required = sorted(v.name for v in verdicts if v.required and not v.passed)
    return {
        "schema": REPORT_SCHEMA,
        "accepted": not failing_required,
        "required_classes": list(required),
        "failing_required_classes": failing_required,
        "disable_classes": sorted(v.name for v in verdicts if not v.passed),
        "per_class": [
            {
                "class": v.name,
                "passed": v.passed,
                "required": v.required,
                "failed_metrics": list(v.failed_metrics),
                "metrics": v.metrics,
                "thresholds": v.thresholds,
            }
            for v in verdicts
        ],
    }


def acceptance_from_evaluation_report(
    report: dict[str, Any],
    config: dict[str, Any],
    *,
    predicted_axis: str = "rows",
) -> dict[str, Any]:
    """Aplica la puerta a un reporte de evaluate_yolo26_lab (usa su matriz)."""

    quality = report.get("quality")
    if not isinstance(quality, dict):
        raise AcceptanceError("evaluation report has no 'quality' section")
    matrix = quality.get("confusion_matrix")
    labels = quality.get("confusion_matrix_labels")
    if not isinstance(matrix, list) or not isinstance(labels, list):
        raise AcceptanceError("evaluation report lacks confusion_matrix/labels")
    per_class = per_class_from_confusion_matrix(
        matrix, [str(item) for item in labels], predicted_axis=predicted_axis
    )
    thresholds = load_acceptance_thresholds(config)
    return compute_acceptance(per_class, thresholds)


def build_acceptance_report(
    config_path: Path,
    evaluation_report: Path,
    *,
    predicted_axis: str = "rows",
) -> dict[str, Any]:
    evidence = load_verified_evaluation(config_path, evaluation_report)
    acceptance = acceptance_from_evaluation_report(
        evidence.evaluation, evidence.config, predicted_axis=predicted_axis
    )
    acceptance["source"] = evidence.source_binding(predicted_axis=predicted_axis)
    return acceptance


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument(
        "--evaluation-report",
        required=True,
        type=Path,
        help="JSON de evaluate_yolo26_lab.py (con quality.confusion_matrix)",
    )
    parser.add_argument("--predicted-axis", choices=("rows", "cols"), default="rows")
    parser.add_argument("--report", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        acceptance = build_acceptance_report(
            args.config,
            args.evaluation_report,
            predicted_axis=args.predicted_axis,
        )
    except (AcceptanceError, OSError, json.JSONDecodeError) as exc:
        print(
            json.dumps({"schema": REPORT_SCHEMA, "ok": False, "error": str(exc)}),
            file=sys.stderr,
        )
        return 2
    rendered = (
        json.dumps(acceptance, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    )
    if args.report is None:
        print(rendered, end="")
    else:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered, encoding="utf-8")
    return 0 if acceptance["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
